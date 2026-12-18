using System;
using System.IO;
using System.Net;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Text;
using System.Text.RegularExpressions;
using System.Security.Cryptography;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Net.NetworkInformation;
using System.Threading;
using System.Threading.Tasks;

namespace Evermore {
public sealed class Profile {
    public readonly string IP, Key, PathWS, Id;
    public Profile(string text) {
        Key=(text??"").Trim();
        if(Key.Length>768) throw new FormatException();
        var m=Regex.Match(Key,@"\Avmess://([0-9a-fA-F-]{36})@([0-9.]{7,15}):80\?type=ws&path=([^&#\s]+)(?:#[^\r\n]*)?\z");
        Guid uuid; IPAddress ip;
        if(!m.Success || !Guid.TryParseExact(m.Groups[1].Value,"D",out uuid) || uuid==Guid.Empty
           || !IPAddress.TryParse(m.Groups[2].Value,out ip) || ip.ToString()!=m.Groups[2].Value) throw new FormatException();
        var b=ip.GetAddressBytes();
        if(b.Length!=4||b[0]==0||b[0]==127||b[0]>=224||b[0]==10||b[0]==169&&b[1]==254||
           b[0]==192&&b[1]==168||b[0]==172&&b[1]>=16&&b[1]<=31)throw new FormatException();
        Id=uuid.ToString("D"); IP=ip.ToString(); PathWS=Uri.UnescapeDataString(m.Groups[3].Value);
        if(!Regex.IsMatch(PathWS,@"\A/[a-zA-Z0-9_./~-]{0,180}\z"))throw new FormatException();
    }
    public string Config() {
        return @"{""log"":{""level"":""warn""},""dns"":{""servers"":[{""type"":""https"",""tag"":""secure"",""server"":""1.1.1.1"",""detour"":""vpn""}],""final"":""secure""},""inbounds"":[{""type"":""tun"",""interface_name"":""Evermore"",""address"":[""172.29.231.1/30"",""fdfe:1234:abcd::1/126""],""mtu"":1400,""auto_route"":true,""strict_route"":true,""stack"":""mixed"",""route_exclude_address"":[""192.0.2.1/32""]}],""outbounds"":[{""type"":""vmess"",""tag"":""vpn"",""server"":""192.0.2.1"",""server_port"":80,""uuid"":""00000000-0000-4000-8000-000000000001"",""security"":""auto"",""transport"":{""type"":""ws"",""path"":""/test""}}],""route"":{""auto_detect_interface"":true,""rules"":[{""port"":53,""action"":""hijack-dns""}],""final"":""vpn""}}".Replace("192.0.2.1",IP).Replace("00000000-0000-4000-8000-000000000001",Id).Replace("/test",PathWS);
    }
}
public static class KeyStore {
    static readonly string dir=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"EvermoreVPN");
    static readonly string file=Path.Combine(dir,"profile.dpapi");
    public static Profile Read(){return File.Exists(file)?new Profile(Encoding.UTF8.GetString(ProtectedData.Unprotect(File.ReadAllBytes(file),null,DataProtectionScope.CurrentUser))):null;}
    public static void Save(Profile p){
        Directory.CreateDirectory(dir);
        string tmp=Path.Combine(dir,Guid.NewGuid().ToString("N"));
        try {
            File.WriteAllBytes(tmp,ProtectedData.Protect(Encoding.UTF8.GetBytes(p.Key),null,DataProtectionScope.CurrentUser));
            if(File.Exists(file)) File.Replace(tmp,file,null); else File.Move(tmp,file);
        } finally {File.Delete(tmp);}
    }
    public static void Delete(){File.Delete(file);}
}
[DataContract] public class Release {
    [DataMember] public string tag_name;
    [DataMember] public bool draft;
    [DataMember] public bool prerelease;
    [DataMember] public Asset[] assets;
}
[DataContract] public class Asset { [DataMember] public string name; }
public static class Updates {
    public const string Current="1.0.0", Repo="ailiaytmama/evermore-proxy-tg";
    public const string Page="https://github.com/"+Repo+"/releases";
    public static string Newest(Stream stream, string current=Current) {
        var items=(Release[])new DataContractJsonSerializer(typeof(Release[])).ReadObject(stream);
        Version best=new Version(current); string result=null;
        foreach(var r in items) {
            if(r==null||r.draft||r.prerelease||r.assets==null||!Regex.IsMatch(r.tag_name??"", @"\Apc-v\d+\.\d+\.\d+\z")) continue;
            Version v;
            if(!Version.TryParse(r.tag_name.Substring(4),out v)||v<=best)continue;
            if(!Array.Exists(r.assets,a=>a!=null&&Regex.IsMatch(a.name??"", @"(?i)^Evermore.*\.(zip|exe)$")))continue;
            best=v;result=r.tag_name.Substring(4);
        }
        return result;
    }
    public static string Check(){
        var req=(HttpWebRequest)WebRequest.Create("https://api.github.com/repos/"+Repo+"/releases?per_page=100");
        req.UserAgent="Evermore-Windows/"+Current;req.Timeout=6000;req.ReadWriteTimeout=6000;
        req.AutomaticDecompression=DecompressionMethods.GZip;req.AllowAutoRedirect=false;
        using(var response=req.GetResponse())
        using(var input=response.GetResponseStream())return Newest(input);
    }
}
public class Tunnel : IDisposable {
    IntPtr job; Process p;
    [DllImport("kernel32.dll")] static extern IntPtr CreateJobObject(IntPtr attr,string name);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr job,int type,IntPtr data,uint size);
    [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr job,IntPtr proc);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
    [DllImport("kernel32.dll")] static extern bool AttachConsole(uint id);
    [DllImport("kernel32.dll")] static extern bool FreeConsole();
    [DllImport("kernel32.dll")] static extern bool SetConsoleCtrlHandler(IntPtr fn,bool add);
    [DllImport("kernel32.dll")] static extern bool GenerateConsoleCtrlEvent(uint e,uint group);
    static void Verify(string path,string hash){
        using(var sha=SHA256.Create())using(var f=File.OpenRead(path)){
            if(BitConverter.ToString(sha.ComputeHash(f)).Replace("-","").ToLowerInvariant()!=hash)
                throw new InvalidDataException();
        }
    }
    public bool Alive { get {return p!=null && !p.HasExited;} }
    public static bool Adapter(){
        foreach(var nic in NetworkInterface.GetAllNetworkInterfaces())
            if(nic.Name=="Evermore" && nic.OperationalStatus==OperationalStatus.Up)
                foreach(var a in nic.GetIPProperties().UnicastAddresses)
                    if(a.Address.ToString()=="172.29.231.1")return true;
        return false;
    }
    public void Start(Profile profile) {
        string dir=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"engine");
        string exe=Path.Combine(dir,"sing-box.exe");
        Verify(exe,"60b7336156e510111d69ebe58a82d3cef4f96450ee1c4aa65927bd2c4bf4f663");
        Verify(Path.Combine(dir,"libcronet.dll"),"605af9efeb8daeab3926f6c3f34e0f075edf31645e2952be2e2a5dca13a97fc2");
        if(Adapter())throw new InvalidOperationException();
        // x64 JOBOBJECT_EXTENDED_LIMIT_INFORMATION: kill the child on unexpected GUI exit.
        job=CreateJobObject(IntPtr.Zero,null);
        var data=Marshal.AllocHGlobal(144);
        try{
            Marshal.Copy(new byte[144],0,data,144); Marshal.WriteInt32(data,16,0x2000);
            if(job==IntPtr.Zero||!SetInformationJobObject(job,9,data,144))throw new IOException();
        }finally{Marshal.FreeHGlobal(data);}
        var info=new ProcessStartInfo(exe,"run -c stdin --disable-color"){
            WorkingDirectory=dir,UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,
            RedirectStandardError=true,RedirectStandardOutput=true
        };
        p=Process.Start(info);
        if(!AssignProcessToJobObject(job,p.Handle)) {p.Kill();throw new IOException();}
        p.BeginOutputReadLine(); p.BeginErrorReadLine();
        var json=Encoding.UTF8.GetBytes(profile.Config());
        p.StandardInput.BaseStream.Write(json,0,json.Length);
        p.StandardInput.BaseStream.Close();
    }
    public void Dispose(){
        try{
            if(Alive){
                if(AttachConsole((uint)p.Id)){
                    try{ if(SetConsoleCtrlHandler(IntPtr.Zero,true)){GenerateConsoleCtrlEvent(0,0);p.WaitForExit(2600);} }
                    finally{FreeConsole();}
                }
                if(Alive){p.Kill();p.WaitForExit(1200);}
            }
        }catch{}finally{
            if(job!=IntPtr.Zero){CloseHandle(job);job=IntPtr.Zero;}
            if(p!=null){p.Dispose();p=null;}
        }
    }
}
}
