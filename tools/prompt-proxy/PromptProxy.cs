// MIT. Owned local stdio adapter; never sends a model turn on its own.
using System;
using System.Collections.Generic;
using System.Collections.Concurrent;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Security.Cryptography;

class PromptProxy {
  static string Root, Real;
  static readonly object OutputLock=new object();
  static readonly ConcurrentDictionary<string,Dictionary<string,object>> Pending=new ConcurrentDictionary<string,Dictionary<string,object>>();
  static Dictionary<string,object> Reservation;
  static DateTime ReservedAt;
  static JavaScriptSerializer Json(){return new JavaScriptSerializer{MaxJsonLength=32*1024*1024,RecursionLimit=128};}
  static Dictionary<string,object> Obj(object v){return v as Dictionary<string,object>;}
  static object Get(Dictionary<string,object> d,string k){object v;return d!=null&&d.TryGetValue(k,out v)?v:null;}
  static string Str(object v){return v as string;}
  static bool True(object v){return v is bool&&(bool)v;}
  static Dictionary<string,object> Map(params object[] pairs){var d=new Dictionary<string,object>();for(int i=0;i<pairs.Length;i+=2)d[(string)pairs[i]]=pairs[i+1];return d;}
  static Dictionary<string,object> Read(string name){string p=Path.Combine(Root,name);return File.Exists(p)?Obj(Json().DeserializeObject(File.ReadAllText(p,Encoding.UTF8))):new Dictionary<string,object>();}
  static void Write(string name,object value){string path=Path.Combine(Root,name),tmp=path+"."+Guid.NewGuid().ToString("N")+".tmp";Directory.CreateDirectory(Path.GetDirectoryName(path));File.WriteAllText(tmp,Json().Serialize(value),new UTF8Encoding(false));try{if(File.Exists(path))File.Replace(tmp,path,null);else File.Move(tmp,path);}finally{if(File.Exists(tmp))File.Delete(tmp);}}
  static string BindingName(string id){if(id==null||!Regex.IsMatch(id,@"^[a-zA-Z0-9_-]{1,128}$"))throw new ArgumentException("Invalid thread ID");return Path.Combine("bindings",id+".json");}
  static Dictionary<string,object> Binding(string id){var p=Read(BindingName(id));return p.Count==0?null:p;}
  static T Locked<T>(Func<T> body){string key;using(var sha=SHA256.Create())key=BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(Root.ToLowerInvariant()))).Replace("-","");using(var m=new Mutex(false,"Local\\PromptHelper-"+key)){bool held=false;try{try{held=m.WaitOne(10000);}catch(AbandonedMutexException){held=true;}if(!held)throw new IOException("Prompt settings are busy");return body();}finally{if(held)m.ReleaseMutex();}}}
  const string WorkProfileId="builtin-work";
  const string AuditProfileId="builtin-audit";
  static bool IsBuiltinId(string id){return id==WorkProfileId||id==AuditProfileId;}
  static Dictionary<string,object> WorkProfile(){
    string text=Str(Get(Read("native-blocks.json"),"workBase"));
    if(String.IsNullOrEmpty(text))throw new IOException("Built-in Work instructions are missing");
    return Map("id",WorkProfileId,"name","Work 方案","origin","codex",
      "base",Map("mode","replace","text",text),"developer",Map("mode","native","text",""),
      "nontechnical","native","writing","native");
  }
  static Dictionary<string,object> AuditProfile(){
    string text=Str(Get(Read("native-blocks.json"),"auditBase"));
    if(String.IsNullOrEmpty(text))throw new IOException("Built-in Audit instructions are missing");
    return Map("id",AuditProfileId,"name","审查结算方案","origin","codex", "base",Map("mode","replace","text",text),"developer",Map("mode","native","text",""),"nontechnical","native","writing","native","sandbox","read-only","approvalPolicy","never");
  }
  static object[] CustomProfiles(Dictionary<string,object> s){
    var profiles=new List<object>();
    foreach(var p in (object[])s["profiles"])if(!IsBuiltinId(Str(Get(Obj(p),"id"))))profiles.Add(p);
    return profiles.ToArray();
  }
  static Dictionary<string,object> Settings(){
    var s=Read("profiles.json");
    if(s.Count==0)s=Map("version",1,"enabled",false,"selected","default","profiles",new object[]{Map("id","default","name","自定义 / Custom","base",Map("mode","native","text",""),"developer",Map("mode","native","text",""),"nontechnical","native","writing","native")});
    var profiles=new List<object>(CustomProfiles(s));profiles.Add(WorkProfile());profiles.Add(AuditProfile());s["profiles"]=profiles.ToArray();
    s["bindings"]=new Dictionary<string,object>();return s;
  }
  static void Validate(Dictionary<string,object> s){
    if(s==null||!(Get(s,"enabled") is bool)||Convert.ToString(Get(s,"version"))!="1")throw new ArgumentException("Invalid settings");
    var profiles=Get(s,"profiles") as object[];if(profiles==null||profiles.Length==0||profiles.Length>52)throw new ArgumentException("Invalid profile list");var ids=new HashSet<string>();bool selected=false;
    foreach(var v in profiles){var p=Obj(v);ValidateProfile(p);var id=Str(Get(p,"id"));if(!ids.Add(id))throw new ArgumentException("Duplicate profile ID");if(id==Str(Get(s,"selected")))selected=true;}if(!selected)throw new ArgumentException("Selected profile missing");
  }
  static void ValidateProfile(Dictionary<string,object> p){
    if(p==null||String.IsNullOrWhiteSpace(Str(Get(p,"id")))||String.IsNullOrWhiteSpace(Str(Get(p,"name"))))throw new ArgumentException("Invalid profile");
    var origin=Get(p,"origin");if(p.ContainsKey("origin")&&(!(origin is string)||(Str(origin)!="native"&&Str(origin)!="codex"&&Str(origin)!="work")))throw new ArgumentException("Invalid profile origin");
    foreach(string k in new[]{"base","developer"}){var f=Obj(Get(p,k));var mode=Str(Get(f,"mode"));var text=Str(Get(f,"text"));if((mode!="native"&&mode!="replace")||text==null||text.Length>200000)throw new ArgumentException("Invalid instruction field");}
    foreach(string k in new[]{"nontechnical","writing"}){var v=Str(Get(p,k));if(v!="native"&&v!="on"&&v!="off")throw new ArgumentException("Invalid block choice");}
  }
  static Dictionary<string,object> Selected(Dictionary<string,object> s){if(!True(Get(s,"enabled")))return null;foreach(var v in (object[])s["profiles"]){var p=Obj(v);if(Str(Get(p,"id"))==Str(Get(s,"selected")))return Obj(Json().DeserializeObject(Json().Serialize(p)));}throw new ArgumentException("Selected profile missing");}
  static string Block(string text,string title,string choice,string body){
    if(choice=="native")return text;var result=new List<string>();bool inside=false;char fence='\0';int count=0;
    foreach(var line in text.Split('\n')){string trim=line.TrimStart();var match=Regex.Match(trim,@"^(`{3,}|~{3,})");if(match.Success){char c=match.Value[0];if(fence=='\0')fence=c;else if(fence==c)fence='\0';}
      if(fence=='\0'&&line.Trim()=="### "+title){if(++count>1)throw new ArgumentException("Duplicate block: "+title);inside=true;continue;}
      if(inside&&fence=='\0'&&Regex.IsMatch(trim,@"^(#{1,3}\s|</?app-context>|<skills_instructions>|</skills_instructions>|<tools>|<permissions instructions>)"))inside=false;
      if(!inside)result.Add(line);
    }
    text=String.Join("\n",result);if(choice=="off")return text;int i=text.IndexOf("</app-context>",StringComparison.Ordinal);return i<0?text.TrimEnd()+"\n\n"+body+"\n":text.Substring(0,i).TrimEnd()+"\n\n"+body+"\n"+text.Substring(i);
  }
  static Dictionary<string,object> Transform(Dictionary<string,object> args,Dictionary<string,object> p,bool resume){
    ValidateProfile(p);var next=new Dictionary<string,object>(args);var b=Obj(p["base"]);var d=Obj(p["developer"]);
    if(Str(Get(p,"id"))==AuditProfileId){next["sandbox"]="read-only";next["approvalPolicy"]="never";}
    if(Str(b["mode"])=="replace")next["baseInstructions"]=b["text"];
    if(Str(d["mode"])=="replace")next["developerInstructions"]=d["text"];
    string nt=Str(p["nontechnical"]),wr=Str(p["writing"]);
    if(nt!="native"||wr!="native"){
      object existing=Get(next,"developerInstructions");if(existing==null&&resume&&Str(d["mode"])=="native")existing=Get(Obj(Get(p,"resolved")),"developerInstructions");
      if(existing!=null&&!(existing is string))throw new ArgumentException("Unsupported developer instructions");
      if(existing==null&&resume&&Str(d["mode"])=="native")throw new ArgumentException("Resume instructions unavailable");
      var blocks=Read("native-blocks.json");string text=Str(existing)??"";
      text=Block(text,"Non-technical UI",nt,Str(Get(blocks,"nontechnical"))??MissingBlock(nt));
      text=Block(text,"Writing blocks",wr,Str(Get(blocks,"writing"))??MissingBlock(wr));next["developerInstructions"]=text;
    }return next;
  }
  static string MissingBlock(string choice){if(choice=="on")throw new IOException("Verified instruction template missing");return "";}
  static string Id(object id){return Json().Serialize(id);}
  static void Emit(string line){lock(OutputLock){Console.Out.WriteLine(line);Console.Out.Flush();}}
  static void Error(object id,Exception error){Emit(Json().Serialize(Map("id",id,"error",Map("code",-32080,"message","PROMPT_HELPER: "+error.Message))));}
  static bool Custom(Dictionary<string,object> request){
    string method=Str(Get(request,"method"));if(method==null||!method.StartsWith("prompt-helper/",StringComparison.Ordinal))return false;
    try{object result=Locked(()=>{
      if(method=="prompt-helper/ping")return (object)Map("version",1,"transport","stdio-final","scope","local","root",Root);
      if(method=="prompt-helper/settings.read")return Settings();
      if(method=="prompt-helper/settings.write"){var s=Obj(Get(Obj(Get(request,"params")),"settings"));Validate(s);s=new Dictionary<string,object>(s);s.Remove("bindings");var custom=CustomProfiles(s);if(custom.Length>50)throw new ArgumentException("Invalid profile list");s["profiles"]=custom;Write("profiles.json",s);return Settings();}
      if(method=="prompt-helper/capture.read")return Read("capture.json");
      if(method=="prompt-helper/thread.profile")return Binding(Str(Get(Obj(Get(request,"params")),"threadId")));
      if(method=="prompt-helper/creation.reserve"){
        if(Reservation!=null&&(DateTime.UtcNow-ReservedAt).TotalSeconds<60)throw new IOException("Another creation is in progress");
        var supplied=Obj(Get(Obj(Get(request,"params")),"profile"));
        Dictionary<string,object> profile;
        if(supplied!=null){
          ValidateProfile(supplied);
          string id=Str(Get(supplied,"id"));
          if(IsBuiltinId(id)){
            var auth=id==WorkProfileId?WorkProfile():AuditProfile();
            var suppliedBase=Obj(Get(supplied,"base"));var authBase=Obj(Get(auth,"base"));var developer=Obj(Get(supplied,"developer"));
            bool modified=Str(Get(suppliedBase,"mode"))!="replace"||Str(Get(suppliedBase,"text"))!=Str(Get(authBase,"text"))||Str(Get(developer,"mode"))!="native"||Str(Get(developer,"text"))!=""||Str(Get(supplied,"nontechnical"))!="native"||Str(Get(supplied,"writing"))!="native";
            if(id==AuditProfileId){
              if(modified||(supplied.ContainsKey("origin")&&Str(Get(supplied,"origin"))!="codex")||(Get(supplied,"sandbox")!=null&&Str(Get(supplied,"sandbox"))!="read-only")||(Get(supplied,"approvalPolicy")!=null&&Str(Get(supplied,"approvalPolicy"))!="never"))throw new ArgumentException("Built-in Audit profile cannot be modified");
            }else{
              string origin=Str(Get(supplied,"origin"));
              if(modified||(origin!="codex"&&origin!="work"))throw new ArgumentException("Built-in profile instructions cannot be modified");
              auth["origin"]=origin;
            }
            profile=auth;
          }else profile=Obj(Json().DeserializeObject(Json().Serialize(supplied)));
        }
        else profile=Selected(Settings());
        if(profile==null)throw new ArgumentException("Enable a profile before reserving creation");
        var early=Obj(Get(Obj(Get(request,"params")),"earlyOrigin"));
        string selectedOrigin=Str(Get(profile,"origin"))??"native";
        if(early==null&&selectedOrigin!="native")throw new ArgumentException("Explicit origin requires early creation evidence");
        if(early!=null){
          var after=Obj(Get(early,"after"));var before=Obj(Get(early,"before"));
          foreach(var v in new[]{before,after}){if(v==null||!(Get(v,"present") is bool)||(Get(v,"serviceName")!=null&&!(Get(v,"serviceName") is string)))throw new ArgumentException("Invalid origin evidence");if(!True(Get(v,"present"))&&Get(v,"serviceName")!=null)throw new ArgumentException("Inconsistent origin evidence");}
          if(selectedOrigin=="codex"&&True(Get(after,"present")))throw new ArgumentException("Codex origin must be absent before planning");
          if(selectedOrigin=="work"&&(!True(Get(after,"present"))||Str(Get(after,"serviceName"))!="codex_work_desktop"))throw new ArgumentException("Work origin is not set before planning");
        }
        Reservation=Map("ticket",Guid.NewGuid().ToString("N"),"profile",profile,"earlyOrigin",early);ReservedAt=DateTime.UtcNow;return Reservation;
      }
      if(method=="prompt-helper/creation.cancel"){
        if(Reservation!=null&&Str(Get(Reservation,"ticket"))==Str(Get(Obj(Get(request,"params")),"ticket")))Reservation=null;return Map("ok",true);
      }
      throw new ArgumentException("Unsupported helper method");
    });Emit(Json().Serialize(Map("id",Get(request,"id"),"result",result)));}catch(Exception e){Error(Get(request,"id"),e);}return true;
  }
  static string Incoming(string line){
    var req=Obj(Json().DeserializeObject(line));if(req==null)return line;if(Custom(req))return null;
    string method=Str(Get(req,"method"));var args=Obj(Get(req,"params"));if(args==null)return line;
    if(method=="turn/start"&&args.ContainsKey("threadId")){
      var binding=Binding(Str(Get(args,"threadId")));
      if(Str(Get(binding,"id"))==AuditProfileId){
        var sandbox=Get(args,"sandbox");var approval=Get(args,"approvalPolicy");var policy=Get(args,"sandboxPolicy");
        if((sandbox!=null&&!(sandbox is string&&Str(sandbox)=="")&&Str(sandbox)!="read-only")||(approval!=null&&!(approval is string&&Str(approval)=="")&&Str(approval)!="never")||(policy!=null&&!(policy is string&&Str(policy)=="")&&Str(Get(Obj(policy),"type"))!="readOnly"))throw new IOException("Audit thread is locked to read-only sandbox and never approval policy");
      }
      return line;
    }
    if(method!="thread/start"&&method!="thread/resume")return line;
    return Locked(()=>{
      var settings=Settings();Validate(settings);Dictionary<string,object> profile,earlyOrigin=null;
      if(method=="thread/start"){
        var text=Str(Get(args,"developerInstructions"))??"";var marker=Regex.Match(text,@"<prompt-helper-reservation>([a-f0-9]{32})</prompt-helper-reservation>");
        if(!marker.Success){if(Selected(settings)!=null)throw new IOException("Creation was not reserved by the prompt helper. No thread was created; use the helper-connected local creation path.");return line;}
        if(Reservation==null||Str(Get(Reservation,"ticket"))!=marker.Groups[1].Value||(DateTime.UtcNow-ReservedAt).TotalSeconds>60)throw new IOException("Creation reservation expired; create a new chat");
        var selectedOrigin=Str(Get(Obj(Reservation["profile"]),"origin"))??"native";var actualService=Str(Get(args,"serviceName"));
        // The desktop backend can resolve an omitted or null service to its native origin.
        bool desktopCandidate=Get(args,"serviceName")==null||actualService=="codex_desktop"||actualService=="Codex Desktop";
        if(selectedOrigin=="codex"&&!desktopCandidate||selectedOrigin=="work"&&actualService!="codex_work_desktop"){
          Reservation=null;
          string observed;
          if(!args.ContainsKey("serviceName"))observed="absent";
          else if(args["serviceName"]==null)observed="null";
          else if(actualService==null)observed="non-string";
          else observed=Json().Serialize(actualService.Length>128?actualService.Substring(0,128)+"...":actualService);
          throw new IOException("Request source differs from selected profile ("+selectedOrigin+"); serviceName="+observed+". thread/start was not forwarded. Open a new draft.");
        }
        profile=Obj(Reservation["profile"]);earlyOrigin=Obj(Get(Reservation,"earlyOrigin"));Reservation=null;args=new Dictionary<string,object>(args);args["developerInstructions"]=text.Remove(marker.Index,marker.Length);
      }else profile=Binding(Str(Get(args,"threadId")));
      if(profile==null)return line;var transformed=Transform(args,profile,method=="thread/resume");
      var capture=Map("method",method,"threadId",Get(args,"threadId"),"profile",profile["name"],"outcome","prepared","at",DateTime.UtcNow.ToString("o"),"before",Map("baseInstructions",Get(args,"baseInstructions"),"developerInstructions",Get(args,"developerInstructions")),"after",Map("baseInstructions",Get(transformed,"baseInstructions"),"developerInstructions",Get(transformed,"developerInstructions")));
      capture["origin"]=Map("choice",Str(Get(profile,"origin"))??"native","creationInput",earlyOrigin,"wireServiceName",Map("present",args.ContainsKey("serviceName"),"value",Str(Get(args,"serviceName"))));
      Write("capture.json",capture);Pending[Id(Get(req,"id"))]=Map("method",method,"profile",profile,"capture",capture,"request",transformed);req["params"]=transformed;return Json().Serialize(req);
    });
  }
  static string Outgoing(string line){
    Dictionary<string,object> response;try{response=Obj(Json().DeserializeObject(line));}catch{return line;}if(response==null||!response.ContainsKey("id"))return line;
    Dictionary<string,object> pending;if(!Pending.TryRemove(Id(response["id"]),out pending))return line;
    try{return Locked(()=>{
      var capture=Obj(pending["capture"]);capture["outcome"]=Get(response,"error")==null?"returned":"failed";
      if(Get(response,"error")==null&&Str(pending["method"])=="thread/start"){
        var result=Obj(Get(response,"result"));var thread=Obj(Get(result,"thread"));string tid=Str(Get(thread,"id"));if(String.IsNullOrEmpty(tid))throw new IOException("Created thread ID missing");
        var profile=Obj(pending["profile"]);capture["threadId"]=tid;
        var originator=Str(Get(thread,"originator"));
        Obj(capture["origin"])["returnedOriginator"]=originator;
        if(Str(Get(profile,"origin"))=="codex"&&originator!="Codex Desktop"){
          capture["outcome"]="origin_unconfirmed";Write("capture.json",capture);
          return Json().Serialize(Map("id",response["id"],"error",Map("code",-32080,"message","PROMPT_HELPER: Backend created the thread but did not confirm Codex Desktop origin; profile not bound, first turn blocked.")));
        }
        profile["resolved"]=Map("developerInstructions",Get(Obj(pending["request"]),"developerInstructions"));Write(BindingName(tid),profile);
      }
      Write("capture.json",capture);return line;
    });}catch(Exception e){return Json().Serialize(Map("id",response["id"],"error",Map("code",-32080,"message","PROMPT_HELPER: Creation may exist, but its profile was not committed; first turn blocked. "+e.Message)));}
  }
  static string Quote(string s){if(s.Length>0&&s.IndexOfAny(new[]{' ','\t','"'})<0)return s;var b=new StringBuilder("\"");int slashes=0;foreach(char c in s){if(c=='\\'){slashes++;continue;}if(c=='"'){b.Append('\\',slashes*2+1).Append(c);slashes=0;continue;}b.Append('\\',slashes).Append(c);slashes=0;}return b.Append('\\',slashes*2).Append('"').ToString();}
  static int Main(string[] args){
    Console.InputEncoding=new UTF8Encoding(false);Console.OutputEncoding=new UTF8Encoding(false);
    try{
      string configPath=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"proxy-config.json");var config=Obj(Json().DeserializeObject(File.ReadAllText(configPath,Encoding.UTF8)));Real=Path.GetFullPath(Str(Get(config,"realExecutable")));Root=Path.GetFullPath(Str(Get(config,"dataRoot")));
      if(String.Equals(Real,Process.GetCurrentProcess().MainModule.FileName,StringComparison.OrdinalIgnoreCase))throw new IOException("Recursive backend path");
      int listen=Array.IndexOf(args,"--listen");
      bool rpc=Array.IndexOf(args,"app-server")>=0&&Array.IndexOf(args,"--print-startup-config")<0&&Array.IndexOf(args,"generate-json-schema")<0&&Array.IndexOf(args,"generate-ts")<0&&(listen<0||(listen+1<args.Length&&args[listen+1]=="stdio://"));
      // Other CLI subcommands are transparent delegates.
      var start=new ProcessStartInfo(Real,String.Join(" ",Array.ConvertAll(args,Quote))){UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true};if(rpc){start.StandardOutputEncoding=new UTF8Encoding(false);start.StandardErrorEncoding=new UTF8Encoding(false);}
      start.EnvironmentVariables["CODEX_CLI_PATH"]=Real;start.EnvironmentVariables["CODEX_APP_RUNTIME_CLI_PATH"]=Real;
      using(var child=Process.Start(start)){
        if(!rpc){
          // A Windows GUI-owned pipe is not reliably inherited by a second
          // CreateProcess. Forward raw bytes for startup config/version and
          // other CLI modes; do not parse or re-encode their output.
          Task.Run(()=>{try{Console.OpenStandardInput().CopyTo(child.StandardInput.BaseStream);child.StandardInput.Close();}catch(IOException){}catch(ObjectDisposedException){}});
          var output=Task.Run(()=>child.StandardOutput.BaseStream.CopyTo(Console.OpenStandardOutput()));
          var errors=Task.Run(()=>child.StandardError.BaseStream.CopyTo(Console.OpenStandardError()));
          child.WaitForExit();Task.WaitAll(output,errors);return child.ExitCode;
        }
        var stdout=Task.Run(()=>{string line;while((line=child.StandardOutput.ReadLine())!=null)Emit(Outgoing(line));});
        var stderr=Task.Run(()=>{string line;while((line=child.StandardError.ReadLine())!=null)Console.Error.WriteLine(line);});
        string input;while((input=Console.In.ReadLine())!=null){try{string next=Incoming(input);if(next!=null){child.StandardInput.WriteLine(next);child.StandardInput.Flush();}}catch(Exception e){object id=null;try{id=Get(Obj(Json().DeserializeObject(input)),"id");}catch{}Error(id,e);}}
        child.StandardInput.Close();child.WaitForExit();Task.WaitAll(stdout,stderr);return child.ExitCode;
      }
    }catch(Exception e){Console.Error.WriteLine("PROMPT_HELPER: "+e.Message);return 70;}
  }
}
