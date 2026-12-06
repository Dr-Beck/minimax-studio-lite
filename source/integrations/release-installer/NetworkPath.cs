using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;

internal static partial class Installer {
    // Observe adapters without changing Windows routes, proxy settings or VPNs.
    // New groups get new sockets. When the OS itself uses a tunnel, let it route.
    sealed class NetworkPath {
        sealed class Links {
            internal string Key="";
            internal IPAddress Cable,Wifi;
            internal readonly Dictionary<IPAddress,bool> Physical=new Dictionary<IPAddress,bool>();
            internal static Links Read() {
                var links=new Links();
                var keys=new List<string>();
                long fastest=-1;
                foreach(var nic in NetworkInterface.GetAllNetworkInterfaces()) {
                    if(nic.OperationalStatus!=OperationalStatus.Up || nic.NetworkInterfaceType==NetworkInterfaceType.Loopback) continue;
                    var props=nic.GetIPProperties();
                    bool wifi=nic.NetworkInterfaceType==NetworkInterfaceType.Wireless80211;
                    string description=(nic.Name+" "+nic.Description).ToLowerInvariant();
                    bool cable=(nic.NetworkInterfaceType==NetworkInterfaceType.Ethernet ||
                        nic.NetworkInterfaceType==NetworkInterfaceType.GigabitEthernet ||
                        nic.NetworkInterfaceType==NetworkInterfaceType.FastEthernetT) &&
                        !description.Contains("virtual") && !description.Contains("vpn") &&
                        !description.Contains("tunnel") && !description.Contains("tap-") && !description.Contains("wintun");
                    bool gateway=false;
                    foreach(var g in props.GatewayAddresses)
                        if(g.Address.AddressFamily==AddressFamily.InterNetwork && !g.Address.Equals(IPAddress.Any)) gateway=true;
                    foreach(var a in props.UnicastAddresses) {
                        var ip=a.Address;
                        if(ip.AddressFamily!=AddressFamily.InterNetwork || ip.ToString().StartsWith("169.254.")) continue;
                        keys.Add(nic.Id+"="+ip+"/"+gateway);
                        if(!gateway || (!wifi && !cable)) continue;
                        links.Physical[ip]=cable;
                        if(wifi) links.Wifi=ip;
                        if(cable && nic.Speed>fastest) { fastest=nic.Speed;links.Cable=ip; }
                    }
                }
                keys.Sort(StringComparer.Ordinal);links.Key=String.Join("|",keys);
                return links;
            }
        }
        readonly Stopwatch clock=Stopwatch.StartNew();
        Links links=new Links();
        IPAddress preferred,previous;
        long lastCheck,lastBytesSeen,trialStart,trialBytes,noticedUntil;
        double average,baseline;
        bool trial;
#if TRANSFER_TEST
        internal static volatile int TestGeneration;
#endif
        internal void Begin() {
            try {
                var next=Links.Read();
                if(next.Key!=links.Key) {
                    preferred=next.Wifi!=null && next.Cable!=null ? next.Cable : null;
                    previous=next.Wifi;
                    trial=preferred!=null;
                    baseline=0;
                }
                links=next;
            } catch(NetworkInformationException) {}
            lock(stateLock) lastBytesSeen=networkBytes;
            lastCheck=clock.ElapsedMilliseconds;
            trialStart=lastCheck;trialBytes=lastBytesSeen;
        }
        static IPAddress DefaultSource(IPEndPoint remote) {
            // UDP Connect selects a local route without transmitting a packet.
            using(var socket=new Socket(remote.AddressFamily,SocketType.Dgram,ProtocolType.Udp)) {
                socket.Connect(remote);
                return ((IPEndPoint)socket.LocalEndPoint).Address;
            }
        }
        internal BindIPEndPoint Binder(HttpWebRequest request) {
            var chosen=preferred;
            var snapshot=links;
            if(chosen==null || request.Proxy!=null && !request.Proxy.IsBypassed(request.RequestUri)) return null;
            return delegate(ServicePoint point,IPEndPoint remote,int retry) {
                if(retry!=0 || remote.AddressFamily!=AddressFamily.InterNetwork) return null;
                try {
                    var current=DefaultSource(remote);
                    if(!snapshot.Physical.ContainsKey(current) || !snapshot.Physical.ContainsKey(chosen)) return null;
                    return new IPEndPoint(chosen,0);
                } catch(SocketException) { return null; }
            };
        }
        void Notice(string ru,string en) {
            noticedUntil=clock.ElapsedMilliseconds+8000;
            lock(stateLock) routeNotice=" · "+LabelFor(ru,en);
        }
        internal bool Refresh() {
            long now=clock.ElapsedMilliseconds;
            if(now-lastCheck<1300) return false;
            long bytes;lock(stateLock) bytes=networkBytes;
            double rate=(bytes-lastBytesSeen)*1000.0/(now-lastCheck);
            lastBytesSeen=bytes;lastCheck=now;
            if(noticedUntil!=0 && now>=noticedUntil) { lock(stateLock) routeNotice="";noticedUntil=0; }
            Links next;
            try { next=Links.Read(); } catch(NetworkInformationException) { return false; }
#if TRANSFER_TEST
            // Exercise the real snapshot change and reconnection path on loopback.
            if(TestGeneration!=0) next.Key+="|test-cable-"+TestGeneration;
#endif
            if(next.Key!=links.Key) {
                var old=links;
                links=next;
                previous=preferred ?? old.Wifi;
                preferred=next.Wifi!=null && next.Cable!=null ? next.Cable : null;
                trial=preferred!=null && previous!=null && !previous.Equals(preferred) && next.Physical.ContainsKey(previous);
                trialStart=now;trialBytes=bytes;baseline=average;average=0;
                Notice("Смена сети…","Reconnecting…");
                return true;
            }
            average=average==0 ? rate : average*.68+rate*.32;
            if(trial && now-trialStart>=10000) {
                trial=false;
                double measured=(bytes-trialBytes)*1000.0/(now-trialStart);
                if(measured==0 || measured<baseline*.65) {
                    preferred=previous;
                    Notice("Возвращаем соединение…","Restoring connection…");
                    return true;
                }
            }
            return false;
        }
    }
}
