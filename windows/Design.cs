using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
namespace Evermore {
public class Design {
    public const int W=440,H=638;
    public string version,ip,notice="",check="Проверяю обновления…",elapsed="";
    public int state; // 0 off, 1 starting, 2 connected, 3 stopping, 4 link unverified
    public static Rectangle[] areas={new Rectangle(155,164,130,130),new Rectangle(24,480,392,55),new Rectangle(24,548,190,43),new Rectangle(226,548,190,43),new Rectangle(18,71,404,58),new Rectangle(90,600,260,32)};
    Graphics g;
    static Color C(string h){return ColorTranslator.FromHtml("#"+h);}
    static GraphicsPath Round(Rectangle r,int n){
        var a=new GraphicsPath();int v=n*2;
        a.AddArc(r.Left,r.Top,v,v,180,90);a.AddArc(r.Right-v,r.Top,v,v,270,90);
        a.AddArc(r.Right-v,r.Bottom-v,v,v,0,90);a.AddArc(r.Left,r.Bottom-v,v,v,90,90);a.CloseFigure();return a;
    }
    void Panel(Rectangle r,int n,string a,string b){
        using(var path=Round(r,n))using(var fill=new LinearGradientBrush(r,C(a),C(b),20f))
        using(var pen=new Pen(Color.FromArgb(32,255,255,255))){g.FillPath(fill,path);g.DrawPath(pen,path);}
    }
    void Label(string t,int x,int y,int w,int h,int size,string color,bool bold=false,bool center=false){
        using(var f=new Font("Segoe UI",size,bold?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Pixel))
        using(var brush=new SolidBrush(C(color)))using(var sf=new StringFormat()){
            sf.LineAlignment=StringAlignment.Center;sf.Alignment=center?StringAlignment.Center:StringAlignment.Near;
            sf.FormatFlags=StringFormatFlags.NoWrap;sf.Trimming=StringTrimming.EllipsisCharacter;
            g.DrawString(t,f,brush,new RectangleF(x,y,w,h),sf);
        }
    }
    public static void Mark(Graphics g,float x,float y,float s){
        string[] rows={"11111000","10000000","10000000","11110111","10000111","10000010","11111000"};
        for(int i=0;i<7;i++)for(int j=0;j<8;j++)if(rows[i][j]=='1')g.FillRectangle(Brushes.White,x+j*s,y+i*s,s+.12f,s+.12f);
    }
    public void Draw(Graphics screen,double clock,int hover) {
        g=screen;g.SmoothingMode=SmoothingMode.AntiAlias;g.TextRenderingHint=TextRenderingHint.AntiAliasGridFit;
        using(var bg=new LinearGradientBrush(new Rectangle(0,0,W,H),C("1C1D39"),C("090D18"),75f))g.FillRectangle(bg,0,0,W,H);
        bool on=state==2, busy=state==1||state==3;
        string accent=on?"53E1B0":"99A5FF";
        for(int i=0;i<5;i++){
            int rad=77+31*i;
            using(var pen=new Pen(Color.FromArgb(32,C(accent))))g.DrawEllipse(pen,220-rad,229-rad,2*rad,2*rad);
        }
        for(int i=0;i<2;i++){
            double t=(clock/3+i*.5)%1;float rad=(float)(64+130*t);
            using(var pen=new Pen(Color.FromArgb((int)(103*(1-t)),C(accent)),1.6f))g.DrawEllipse(pen,220-rad,229-rad,2*rad,2*rad);
        }
        for(int i=0;i<22;i++){
            int r=66+i*2;
            using(var b=new SolidBrush(Color.FromArgb(9-i/3,C(on?"26AE9A":"666BFC"))))g.FillEllipse(b,220-r,229-r,r*2,r*2);
        }
        Panel(new Rectangle(24,20,36,36),12,"718FFF","9969F4");Mark(g,32,29,2.5f);
        Label("Evermore VPN",70,17,223,40,21,"F0F2FF",true);
        Label("v"+Updates.Current,330,21,86,32,13,"9FAAC6",false,true);
        if(version!=null){
            Panel(areas[4],16,"323A72",hover==4?"675AB0":"40316A");
            Label("Доступна версия "+version,33,76,250,23,15,"FFFFFF",true);
            Label("Обновление для Windows",33,99,240,23,12,"CBD1FE");
            Panel(new Rectangle(296,82,112,36),12,"738DFC","8461DA");
            Label("Скачать  ↗",296,82,112,36,14,"FFFFFF",true,true);
        }
        int radius=hover==0?67:64;
        var circle=new Rectangle(220-radius,229-radius,2*radius,2*radius);
        using(var grad=new LinearGradientBrush(circle,C(on?"39CDAA":"729CFF"),C(on?"258998":"916BFE"),45f))g.FillEllipse(grad,circle);
        using(var p=new Pen(Color.FromArgb(105,Color.White),2f))g.DrawArc(p,circle,187,145);
        if(busy)using(var p=new Pen(Brushes.White,4f))g.DrawArc(p,180,189,80,80,(float)(clock*200),245);
        if(!busy)Mark(g,188,201,8);
        string title=new[]{"VPN выключен","Подключение…","VPN подключён","Отключение…","Туннель активен"}[state];
        Label(title,0,305,W,39,26,"F4F5FF",true,true);
        Label(notice.Length>0?notice:(on?elapsed:ip==null?"Добавьте ключ из Telegram-бота":"Готов к подключению"),6,344,W-12,26,14,notice.Length>0?"FFD18D":accent,false,true);
        Panel(new Rectangle(24,388,392,76),20,"232B46","1C2136");
        using(var p=new Pen(C("9CACFF"),1.7f)){
            g.DrawEllipse(p,44,412,28,28);g.DrawEllipse(p,52,412,12,28);g.DrawLine(p,44,426,72,426);}
        Label(ip??"Нет профиля",86,396,224,29,17,"F5F6FF",true);
        Label("VMess  /  WebSocket",86,424,229,27,13,"A8B5D2");
        Panel(new Rectangle(339,409,59,32),12,"333957","303457");Label("TUN",339,409,59,32,13,"B4CAFF",true,true);
        Panel(areas[1],19,hover==1?"829FFF":"6486FC",on?"357F9F":"905FE6");
        Label(busy?(state==1?"Отменить":"Отключение…"):state!=0?"Отключить":ip==null?"Добавить ключ":"Подключить",24,480,392,55,17,"FFFFFF",true,true);
        for(int i=2;i<4;i++)Panel(areas[i],15,hover==i?"333F64":"232A42","1A2034");
        Label(ip==null?"Вставить ключ":"Заменить ключ",24,548,190,43,14,state==0?"E2E9FF":"808BA5",false,true);
        Label("Удалить ключ",226,548,190,43,14,ip!=null&&state==0?"E2E9FF":"808BA5",false,true);
        Label(check,0,600,W,32,12,hover==5?"C3CBFF":"A3AFCC",false,true);
        g=null;
    }
}
}
