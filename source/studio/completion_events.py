"""Durable completion receipts and opt-in push delivery, outside render workers."""
import base64
import copy
import html
import json
import os
import queue
import subprocess
import threading
import urllib.request
from datetime import datetime

from .storage import atomic_json, now


class CompletionEvents:
    def __init__(self, service):
        self.service = service
        self.pending = queue.Queue()
        self.thread = None

    def publish(self, job):
        if job.get('completion_event_status') == job['status']:
            return
        event = self.receipt(job)
        job['completion_event_status'] = job['status']
        settings = self.service.settings.get() if hasattr(self.service, 'settings') else {}
        if not (settings.get('on_complete_url') or settings.get('on_error_url') or settings.get('notify_windows') or settings.get('notify_sound') or job.get('callbacks')):
            return
        self.pending.put((copy.deepcopy(job), event))
        if self.thread is None:
            self.thread=threading.Thread(target=self.run,daemon=True,name='studio-completion-events')
            self.thread.start()

    def run(self):
        while not self.service.closing.is_set() or not self.pending.empty():
            job,event=self.pending.get()
            try:self.deliver(job,event)
            except Exception as exc:
                __import__('traceback').print_exc()
                atomic_json(self.service.store.root/'runtime/logs/notification-error.json',{'job_id':job['id'],'error':str(exc),'at':now()})
            finally:self.pending.task_done()

    def receipt(self, job):
        from .job_status import output
        result=output(self.service,job)
        duration=None
        try:duration=(datetime.fromisoformat(job['updated_at'])-datetime.fromisoformat(job['created_at'])).total_seconds()
        except (KeyError,TypeError,ValueError):pass
        event={'schema':'studio.completion.v1','job_id':job['id'],'prompt_id':job.get('prompt_id'),
               'project_id':job.get('project_id'),'take_id':job.get('result_take_id') or job.get('take_id'),
               'status':job['status'],'video_path':result.get('output_path'),
               'error':job.get('message') if job['status'] in ('failed','interrupted') else None,
               'duration_sec':duration,'created_at':now()}
        folder=self.service.store.root/'runtime/events'
        atomic_json(folder/((job.get('prompt_id') or job['id'])+'.json'),event)
        with (folder/'events.log').open('a',encoding='utf-8') as handle:
            handle.write(json.dumps(event,ensure_ascii=False)+'\n')
        return event

    def deliver(self, job, event):
        folder=self.service.store.root/'runtime/events'
        settings=self.service.settings.get()
        name='on_complete_url' if job['status']=='completed' else 'on_error_url'
        target=(job.get('callbacks') or {}).get(name,settings.get(name,''))
        if target and job['status'] in ('completed','failed','interrupted'):
            body=json.dumps(event,ensure_ascii=False).encode('utf-8')
            class NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self,*args,**kwargs):return None
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
            request=urllib.request.Request(target,data=body,headers={'Content-Type':'application/json','X-Studio-Event-ID':job['id']+':'+job['status']})
            for attempt in range(3):
                try:
                    with opener.open(request,timeout=5) as response:response.read(4096)
                    break
                except OSError:
                    if attempt==2:
                        atomic_json(folder/(job['id']+'-delivery.json'),{'job_id':job['id'],'status':'failed','attempts':3,'message':'Webhook недоступен. Событие сохранено на диске.'})
                    elif self.service.closing.wait(2**attempt):break
        if settings.get('notify_windows') or settings.get('notify_sound'):
            notify(event,settings)


def notify(event, settings):
    if os.name!='nt':return
    if settings.get('notify_windows'):
        import winreg
        # Per-user identity for the portable, unpackaged app (Windows 10/11).
        # Register only on an explicitly enabled Windows notification.
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r'Software\Classes\AppUserModelId\MiniMaxStudio') as key:
            winreg.SetValueEx(key, 'DisplayName', 0, winreg.REG_SZ, 'MiniMax Studio')
        title='MiniMax Studio · '+('Готово' if event['status']=='completed' else 'Задание '+event['status'])
        message=event.get('error') or event.get('video_path') or 'Результат доступен в Studio.'
        xml='<toast><visual><binding template="ToastGeneric"><text>'+html.escape(title)+'</text><text>'+html.escape(message)+'</text></binding></visual><audio silent="true"/></toast>'
        encoded=base64.b64encode(xml.encode('utf-8')).decode('ascii')
        script="$ErrorActionPreference='Stop'; [Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]>$null; [Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]>$null; $doc=New-Object Windows.Data.Xml.Dom.XmlDocument; $doc.LoadXml([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('"+encoded+"'))); $toast=[Windows.UI.Notifications.ToastNotification]::new($doc); [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('MiniMaxStudio').Show($toast)"
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',base64.b64encode(script.encode('utf-16le')).decode('ascii')],capture_output=True,timeout=10,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    if settings.get('notify_sound'):
        import winsound
        winsound.MessageBeep(winsound.MB_OK)
