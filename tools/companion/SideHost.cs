using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Diagnostics;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows.Forms;
[assembly: AssemblyTitle("PromptHelper 副手")]
[assembly: AssemblyProduct("PromptHelper 副手")]
class SideHost {
 [DllImport("kernel32", CharSet=CharSet.Unicode)] static extern IntPtr LoadLibrary(string file);
 [DllImport("kernel32", CharSet=CharSet.Ansi,ExactSpelling=true)] static extern IntPtr GetProcAddress(IntPtr lib,string name);
 [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
 delegate int Entry(int count,IntPtr[] args);
 static string dir=Path.GetDirectoryName(typeof(SideHost).Assembly.Location);
 static int RunPython(string[] args){
  string home=Path.GetDirectoryName(args[0]);
  string dll=Array.Find(Directory.GetFiles(home,"python3*.dll"),p=>System.Text.RegularExpressions.Regex.IsMatch(p,@"python3\d+\.dll$"));
  IntPtr lib=LoadLibrary(dll);
  if(lib==IntPtr.Zero) throw new Exception("无法加载 "+dll);
  var main=(Entry)Marshal.GetDelegateForFunctionPointer(GetProcAddress(lib,"Py_Main"),typeof(Entry));
  return main(args.Length,Array.ConvertAll(args,Marshal.StringToHGlobalUni));
 }
 [STAThread] static int Main(string[] args){
  try {
   if(args.Length>0 && args[0]!="tray")return RunPython(args);
   bool first;
   using(var mutex=new System.Threading.Mutex(false,@"Local\PromptHelperTray_"+dir.GetHashCode(),out first)){
    if(!first)return 0;
    Application.EnableVisualStyles();
    using(var ui=new SideMenu()){Application.Run();}
   }
   return 0;
  } catch(Exception e){File.AppendAllText(Path.Combine(dir,"side-error.log"),e.ToString());return 1;}
 }
 class SideMenu:ToolStripProfessionalRenderer,IDisposable {
  NotifyIcon tray=new NotifyIcon();
  ContextMenuStrip menu=new ContextMenuStrip();
  Timer timer=new Timer();
  Color accent=Color.FromArgb(234,0,94);
  string last="";
  string cache=Path.Combine(dir,@"..\data\companion-runtime\icons");
  Process task;
  string pending;
  public SideMenu(){
   menu.ShowImageMargin=false;
   menu.Renderer=this;
   menu.BackColor=Color.FromArgb(17,17,19);
   menu.ForeColor=Color.FromArgb(244,244,246);
   menu.Font=new Font("Microsoft YaHei UI",10);
   menu.Padding=new Padding(5);
   menu.AutoSize=false;menu.Size=new Size(164,118);
   foreach(string item in new[]{"打开副手","重启副手","退出副手"}){
    var row=menu.Items.Add(item);
    row.AutoSize=false;row.Size=new Size(164,38);
    row.Click+=(s,e)=>Run(new[]{"open","restart","stop"}[menu.Items.IndexOf(row)]);
   }
   tray.Text="PromptHelper 副手";
   tray.Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
   tray.ContextMenuStrip=menu;
   tray.MouseClick+=(s,e)=>{if(e.Button==MouseButtons.Left)Run("open");};
   Tick();tray.Visible=true;
   timer.Interval=500;timer.Tick+=(s,e)=>Tick();timer.Start();
  }
  void Run(string action){
   if(task!=null)return;
   pending=action;
   task=Process.Start(new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,@"WindowsPowerShell\v1.0\powershell.exe"),
    "-NoProfile -STA -ExecutionPolicy Bypass -File \""+Path.Combine(dir,"SideTray.ps1")+"\" -Action "+action){UseShellExecute=false,CreateNoWindow=true});
  }
  void Tick(){
   if(task!=null && task.HasExited){
    bool done=task.ExitCode==0 && pending=="stop";
    task.Dispose();task=null;
    if(done){Application.ExitThread();return;}
   }
   try{
    string key=File.ReadAllText(Path.Combine(cache,"active.txt")).Trim();
    if(key==last || !System.Text.RegularExpressions.Regex.IsMatch(key,"^[A-F0-9]{6}( [A-F0-9]{6}){2}$"))return;
    string[] parts=key.Split(' ');
    menu.BackColor=ColorTranslator.FromHtml("#"+parts[1]);
    menu.ForeColor=ColorTranslator.FromHtml("#"+parts[2]);
    var next=new Icon(Path.Combine(cache,"companion-"+parts[0]+".ico"),16,16);
    var old=tray.Icon;tray.Icon=next;old.Dispose();
    accent=ColorTranslator.FromHtml("#"+parts[0]);last=key;menu.Invalidate(true);
   }catch(IOException){}catch(ArgumentException){}
  }
  protected override void OnRenderToolStripBorder(ToolStripRenderEventArgs e){
   using(var p=new Pen(Color.FromArgb(65,accent)))e.Graphics.DrawRectangle(p,0,0,menu.Width-1,menu.Height-1);
  }
  protected override void OnRenderMenuItemBackground(ToolStripItemRenderEventArgs e){
   var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;
   int i=menu.Items.IndexOf(e.Item);
   if(e.Item.Selected){
    using(var b=new SolidBrush(Color.FromArgb(40,accent))){
     using(var shape=new GraphicsPath()){
      shape.AddArc(5,1,12,12,180,90);shape.AddArc(147,1,12,12,270,90);
      shape.AddArc(147,25,12,12,0,90);shape.AddArc(5,25,12,12,90,90);
      shape.CloseFigure();g.FillPath(b,shape);
     }
    }
   }
   var state=g.Save();g.TranslateTransform(5,0);
   using(var p=new Pen(accent,1.7f)){
    p.StartCap=p.EndCap=LineCap.Round;
    if(i==0){g.DrawRectangle(p,13,12,16,13);g.DrawLine(p,14,16,28,16);}
    if(i==1){g.DrawArc(p,14,12,14,14,-52,300);g.DrawLines(p,new[]{new Point(27,10),new Point(27,14),new Point(23,14)});}
    if(i==2){g.DrawArc(p,14,12,14,14,-50,280);g.DrawLine(p,21,10,21,18);}
   g.Restore(state);
   }
  }
  protected override void OnRenderItemText(ToolStripItemTextRenderEventArgs e){
   TextRenderer.DrawText(e.Graphics,e.Text,menu.Font,new Rectangle(47,0,110,38),menu.ForeColor,TextFormatFlags.VerticalCenter|TextFormatFlags.Left);
  }
  public void Dispose(){timer.Dispose();tray.Visible=false;tray.Icon.Dispose();tray.Dispose();menu.Dispose();}
 }
}


