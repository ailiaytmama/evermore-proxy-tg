using System;
using System.Diagnostics;
using System.Windows.Forms;
using System.Drawing;
using System.Net;
using System.Threading.Tasks;
using System.Security.Principal;
using System.Reflection;
[assembly:AssemblyVersion(Evermore.Updates.Current+".0")]
namespace Evermore {
class Window:Form {
    Design d=new Design();
    Profile profile;
    Tunnel tunnel;
    bool checking;
    int hover=-1;
    Stopwatch clock=Stopwatch.StartNew(),session=new Stopwatch();
    long last;
    Timer timer=new Timer{Interval=40};
    [STAThread] static void Main(){
        Application.EnableVisualStyles();
        ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
        if(!new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator)){
            try{Process.Start(new ProcessStartInfo(Application.ExecutablePath){UseShellExecute=true,Verb="runas"});}
            catch{MessageBox.Show("Для создания адаптера VPN нужны права администратора.","Evermore VPN");}
            return;
        }
        bool first;
        using(var mutex=new System.Threading.Mutex(true,@"Local\EvermoreVPNDesktop",out first)){
            if(first)Application.Run(new Window());else MessageBox.Show("Evermore уже открыт.");
        }
    }
    public Window(){
        Text="Evermore VPN"; Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        FormBorderStyle=FormBorderStyle.FixedSingle;MaximizeBox=false;StartPosition=FormStartPosition.CenterScreen;
        AutoScaleMode=AutoScaleMode.None;DoubleBuffered=true;
        double scale=Math.Min(1,(Screen.PrimaryScreen.WorkingArea.Height-45)/638.0);
        ClientSize=new Size((int)(440*scale),(int)(638*scale));
        try{profile=KeyStore.Read();if(profile!=null)d.ip=profile.IP;}catch{d.notice="Не удалось прочитать ключ. Добавьте заново.";}
        Shown+=delegate{timer.Start();Check();};
        timer.Tick+=delegate{
            if(tunnel!=null && clock.ElapsedMilliseconds-last>500){last=clock.ElapsedMilliseconds;MonitorTunnel();}
            if(WindowState!=FormWindowState.Minimized)Invalidate();
        };
        FormClosed+=delegate{timer.Dispose();if(tunnel!=null){tunnel.Dispose();tunnel=null;}};
        KeyDown+=(s,e)=>{if(e.KeyCode==Keys.F5)Check();else if(e.KeyCode==Keys.Space)ClickArea(1);else if(e.KeyCode==Keys.K&&e.Control)ClickArea(2);};
    }
    async void Check(){
        if(checking)return;
        checking=true;d.check="Проверяю обновления…";
        try{d.version=await Task.Run(()=>Updates.Check());d.check=d.version==null?"Новых версий нет · Проверить ещё":"Проверить обновления";}
        catch{d.check="Нет связи с GitHub · Повторить";}
        finally{checking=false;}
    }
    protected override void OnPaint(PaintEventArgs e){
        e.Graphics.ScaleTransform(ClientSize.Width/440f,ClientSize.Height/638f);
        d.Draw(e.Graphics,clock.Elapsed.TotalSeconds,hover);
    }
    int Hit(MouseEventArgs e){
        for(int i=0;i<6;i++){
            if((i==4&&d.version==null)||((i==2||i==3)&&d.state!=0)||(i==3&&profile==null))continue;
            if(Design.areas[i].Contains(e.X*440/ClientSize.Width,e.Y*638/ClientSize.Height))return i;
        }
        return -1;
    }
    protected override void OnMouseMove(MouseEventArgs e){hover=Hit(e);Cursor=hover<0?Cursors.Default:Cursors.Hand;}
    protected override void OnMouseLeave(EventArgs e){hover=-1;}
    protected override void OnMouseClick(MouseEventArgs e){if(e.Button==MouseButtons.Left)ClickArea(Hit(e));}
    void ClickArea(int i){
        if(i==5){Check();return;}
        if(i==4&&d.version!=null){
            try{Process.Start(new ProcessStartInfo(Updates.Page+"/tag/pc-v"+d.version){UseShellExecute=true});}
            catch{MessageBox.Show(Updates.Page,"Откройте в браузере");}return;
        }
        if(i==0||i==1){
            if(tunnel!=null){Stop("");return;}
            if(profile==null){Edit();return;}
            d.state=1;d.notice="Запускаю туннель…";Refresh();
            tunnel=new Tunnel();
            try{tunnel.Start(profile);session.Restart();}
            catch(System.IO.InvalidDataException){Stop("Файлы ядра изменены. Распакуйте архив заново.");}
            catch{Stop("Не удалось запустить VPN. Проверьте папку engine.");}
        }else if(d.state==0&&i==2)Edit();
        else if(i==3&&d.state==0&&MessageBox.Show(this,"Удалить ключ с этого ПК?","Evermore VPN",MessageBoxButtons.YesNo)==DialogResult.Yes){
            try{KeyStore.Delete();profile=null;d.ip=null;d.notice="";}catch{d.notice="Не удалось удалить ключ.";}
        }
    }
    void Edit(){
        using(var f=new Form{Text="Ключ Evermore",ClientSize=new Size(390,146),StartPosition=FormStartPosition.CenterParent,FormBorderStyle=FormBorderStyle.FixedDialog,MaximizeBox=false,MinimizeBox=false,Font=new Font("Segoe UI",10)}){
            var box=new TextBox{Left=15,Top=53,Width=360,UseSystemPasswordChar=true,MaxLength=1024};
            var paste=new Button{Text="Вставить",Left=15,Top=94,Width=125,Height=34};
            var save=new Button{Text="Сохранить",Left=250,Top=94,Width=125,Height=34};
            paste.Click+=delegate{try{box.Text=Clipboard.GetText();}catch{MessageBox.Show("Вставьте ключ вручную.");}};
            save.Click+=delegate{
                try{var next=new Profile(box.Text);KeyStore.Save(next);profile=next;d.ip=next.IP;d.notice="";f.Close();}
                catch(FormatException){MessageBox.Show(f,"Нужна полная ссылка vmess:// из команды /key.");}
                catch{MessageBox.Show(f,"Windows не удалось сохранить ключ.");}
            };
            f.Controls.AddRange(new Control[]{new Label{Text="Скопируйте ссылку vmess:// из /key в боте.",Left=14,Top=14,Width=360,Height=34},box,paste,save});
            f.AcceptButton=save;f.ShowDialog(this);
        }
    }
    void Stop(string msg){
        d.state=3;d.notice="";Refresh();tunnel.Dispose();tunnel=null;d.state=0;d.notice=msg;session.Reset();
    }
    void MonitorTunnel(){
        try{
            if(!tunnel.Alive){Stop("Ядро остановилось. Проверьте другие VPN.");return;}
            if(!Tunnel.Adapter()){
                if(d.state!=1||session.Elapsed.TotalSeconds>15)Stop("Адаптер VPN недоступен.");
                return;
            }
            if(d.state==1){d.state=4;d.notice="Проверяю доступ в интернет…";Probe(tunnel);}
            d.elapsed=session.Elapsed.ToString(@"hh\:mm\:ss");
        }catch{Stop("Не удалось проверить адаптер Windows.");}
    }
    async void Probe(Tunnel active){
        bool ok=await Task.Run(()=>{
            try{
                var request=(HttpWebRequest)WebRequest.Create("https://www.cloudflare.com/cdn-cgi/trace");
                request.Proxy=null;request.Timeout=7500;request.KeepAlive=false;request.AllowAutoRedirect=false;
                using(var reply=(HttpWebResponse)request.GetResponse())return reply.StatusCode==HttpStatusCode.OK;
            }catch{return false;}
        });
        if(tunnel!=active||IsDisposed)return;
        d.state=ok?2:4;d.notice=ok?"":"Нет ответа от сети. Проверьте ключ.";
    }
}
}
