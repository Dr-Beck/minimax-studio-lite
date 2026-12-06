"""Local Studio server. Desktop startup prepares its owned renderer."""
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from studio.engine import local_environment
os.environ.update(local_environment(ROOT))
from studio.http import StudioHTTPServer
from studio.service import Service


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8190)
    parser.add_argument("--desktop", action="store_true", help="Stop when the last Studio window closes")
    parser.add_argument("--agent", action="store_true", help="Owned background host without a desktop; explicit agent close")
    parser.add_argument("--owner-pid", type=int, help="Desktop launcher process; its exit kills this process group")
    parser.add_argument("--cleanup-now", action="store_true", help="Run the already confirmed cleanup after desktop processes exit")
    args = parser.parse_args()
    from studio.patch_installer import ensure_model_layout
    ensure_model_layout(ROOT)
    from studio.overlay_update import apply_metadata
    apply_metadata(ROOT)
    if args.agent and (args.desktop or args.owner_pid or args.cleanup_now):
        parser.error('--agent cannot be combined with desktop/cleanup options')
    if args.agent:
        from studio.storage import read_json
        if read_json(ROOT / 'data/settings.json', {}).get('agent_control_enabled') is not True:
            parser.error('Agent control is disabled')
        from studio.agent_lifetime import host_lock
        # Lifetime lock is released by the OS even on forced termination.
        import contextlib
        lock = contextlib.ExitStack()
        lock.enter_context(host_lock(ROOT, 'agent-host.lock', timeout=0))
        log = ROOT / 'runtime/logs/agent-host.log'
        log.parent.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = log.open('a', encoding='utf-8', buffering=1)
    from studio.data_cleanup import run_pending
    if args.cleanup_now:
        try:
            run_pending(ROOT)
            (ROOT / 'runtime/data-cleanup-error.txt').unlink(missing_ok=True)
        except Exception as exc:
            error = ROOT / 'runtime/data-cleanup-error.txt'
            error.parent.mkdir(parents=True, exist_ok=True)
            error.write_text('Очистка не завершена. Заявка сохранена.\n' + str(exc), encoding='utf-8')
            raise
        return
    from studio.storage import StudioError
    cleanup_error = ROOT / 'runtime/data-cleanup-error.txt'
    try:
        if run_pending(ROOT):os.environ.update(local_environment(ROOT))
        cleanup_error.unlink(missing_ok=True)
    except (OSError, StudioError) as exc:
        cleanup_error.parent.mkdir(parents=True,exist_ok=True)
        cleanup_error.write_text('Очистка отложена: '+str(exc),encoding='utf-8')
        (ROOT/'runtime/data-cleanup-request.json').replace(ROOT/'runtime/data-cleanup-deferred.json')
    from studio.desktop_lifetime import DesktopProcessGroup
    process_group = DesktopProcessGroup() if args.desktop or args.agent else None
    if process_group and args.owner_pid:
        process_group.watch_owner(args.owner_pid, ROOT)
    service = Service(ROOT, agent_mode=args.agent)
    if cleanup_error.is_file():service.startup_warnings.append(cleanup_error.read_text(encoding='utf-8'))
    service.desktop_owner = args.owner_pid if args.desktop else None
    service.desktop_mode = args.desktop
    service.agent_mode = args.agent
    server = StudioHTTPServer(('127.0.0.1',args.port),service)
    if args.desktop:
        import threading
        def prepare_shortcuts():
            try:
                from studio.storage import read_json
                if read_json(ROOT / 'BUILD.json', {}).get('edition') == 'lite':
                    from studio.desktop_shortcut import ensure_on_launch
                    ensure_on_launch(ROOT)
            except Exception as exc:
                print('Shortcut setup deferred:', type(exc).__name__, file=sys.stderr)
        threading.Thread(target=prepare_shortcuts, name='studio-shortcuts', daemon=True).start()
        def prepare_engine():
            try:
                from studio.storage import read_json
                build = read_json(ROOT / 'BUILD.json', {})
                if build.get('edition') == 'lite':
                    with server.setup_admission_lock:
                        server.automatic_setup.prepare_on_open()
                    # The successful setup worker also handles Resume after a pause.
                    return
                if build.get('includes_models') is False:
                    from studio.discovery import inspect_installation
                    s = service.settings.get()
                    inspection = inspect_installation(ROOT, ROOT / s['comfy_path'], s['python_path'], s['text_encoder'])
                    if not any(profile['ready'] for profile in inspection['profiles'].values()):
                        service.engine.startup_error = 'Studio готовится к первому видео. Ход настройки доступен в мастере.'
                        return
                service.engine.start()
            except Exception as exc:
                service.engine.startup_error = str(exc)
        threading.Thread(target=prepare_engine, name='studio-engine-start', daemon=True).start()
    print(f"MiniMax Studio: http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        try:
            service.closing.set()
            service.model_downloads.stop()
            service.portable.cancel()
            service.model_free_portable.cancel()
            service.settings.codex.close()
            service.settings.local_writer.close()
        finally:
            server.server_close()
            if process_group:
                process_group.close()


if __name__ == "__main__":
    main()
