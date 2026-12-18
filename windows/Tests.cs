using System;
using System.IO;
using System.Text;
using Evermore;
class Tests {
 static void Test(string releases,string expected){
    using(var s=new MemoryStream(Encoding.UTF8.GetBytes("["+releases+"]")))
        if(Updates.Newest(s,"1.0.0")!=expected)throw new Exception("release mismatch");
 }
 static void Main(){
    string r="{\"tag_name\":\"pc-v1.0.1\",\"assets\":[{\"name\":\"Evermore-Windows-x64.zip\"}]}";
    Test("",null);Test(r,"1.0.1");Test(r.Replace("1.0.1","1.0.0"),null);
    Test(r.Replace("1.0.1","0.9.9"),null);
    Test(r.Replace("pc-v","android-v"),null);Test(r.Replace(".zip",".apk"),null);
    Test(r.Insert(1,"\"draft\":true,"),null);Test(r.Insert(1,"\"prerelease\":true,"),null);
    Test(r.Replace("1.0.1","1.10.0")+","+r.Replace("1.0.1","1.9.0"),"1.10.0");
    string k="vmess://01234567-89ab-cdef-0123-456789abcdef@203.0.113.42:80?type=ws&path=%2Fabcd#Evermore%20VPN";
    foreach(string bad in new[]{"",k.Replace("abcd#","%22#"),k.Replace("203.0.113.42","127.0.0.1"),k.Replace("ws","tcp")}) {
        try{new Profile(bad);throw new Exception("unexpected valid");}catch(FormatException){}
    }
    var p=new Profile(k);if(p.PathWS!="/abcd")throw new Exception();
    Console.WriteLine(p.Config());
 }
}
