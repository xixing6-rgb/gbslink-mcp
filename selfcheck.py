"""Check the user's actual generated configuration via an independent stdio client."""
import asyncio,json,sys,tomllib
from pathlib import Path
from mcp.client.stdio import stdio_client, StdioServerParameters
from mcp.client.session import ClientSession
ROOT=Path(__file__).resolve().parent
expected={'native_parameters','native_wind_status','native_wind_recover','native_prepare','vent_board','vent_site','suite_modules','module_info','sample_copies','cad_sessions','cad_action','cad_host_identity','job_status','vent_test','radiance_test'}
expected.update({'workflow_status','workflow_render','workflow_stop','native_run','native_collect','handoff_create','handoff_status',
                 'handoff_return','native_profile','model_audit','project_sungrid','study_run','report_table',
                 'drawing_rules','native_artifacts','native_board','sungrid_board','sun_labels','sun_native_board','native_report','native_report_status','native_artifact_scan','native_artifact_status','native_pdf_export'})
expected.update({'native_dxf_compat','native_dxf_status'})
expected.update({'project_wind','project_wind_resume','project_wind_status','project_wind_board'})
expected.update({'project_daylight','project_daylight_resume','project_daylight_status','project_daylight_board'})
expected.update({'native_case_copy','native_sponge_analysis'})
expected.update({'native_doctor','native_annual_load','native_artifact_collect','native_pv_yield'})
expected.update({'native_delivery','native_delivery_check','native_report_images','native_report_tables','native_history'})
async def check():
 try:
  import figures
  if not callable(figures.labels) or not callable(figures.report):
   raise RuntimeError('原生制图组件不可用。请重装本项目。')
 except ImportError as exc:
  raise RuntimeError('日照标注与 CSV 图表依赖不完整。请重新运行 01-setup.cmd。') from exc
 cfg=tomllib.loads((ROOT/'codex.generated.toml').read_text(encoding='utf8'))['mcp_servers']['gbs_link']
 cfg2=json.loads((ROOT/'mcp.generated.json').read_text(encoding='utf8'))['mcpServers']['gbs_link']
 assert Path(cfg2['command'])==Path(cfg['command']) and cfg['args']==cfg2['args'] and cfg['env']==cfg2['env']
 params=StdioServerParameters(command=cfg['command'],args=cfg['args'],env=cfg['env'])
 async with stdio_client(params) as (r,w):
  async with ClientSession(r,w) as s:
   await s.initialize()
   names={x.name for x in (await s.list_tools()).tools}
   assert expected<=names,names
   async def call(name,**kw):
    result=await s.call_tool(name,kw)
    if result.is_error:raise RuntimeError(result.content)
    return result.structured_content or json.loads(result.content[0].text)
   mods=await call('suite_modules')
   diagnostics=await call('native_doctor')
   assert diagnostics['check']=='read_only' and {x['module'] for x in diagnostics['modules']}==set(mods)
   assert len(mods)==13
   active=[m for m,v in mods.items() if v['installed']]
   for m in mods:
    info=await call('module_info',module=m)
    assert len(info['actions'])==mods[m]['actions']
    profile=await call('native_profile',module=m)
    assert profile['required'] and profile['module']==m
    auto=profile['automation']
    assert auto['parameters'] and all(d['writable'] for d in auto['parameters'])
    assert all(d['menu_detected']==(d['command'] in info['actions']) for d in auto['parameters'])
    assert auto["report"]["menu_detected"]==(auto["report"]["command"] in info['actions'])
   assert (await call('drawing_rules'))['count']==36
   ids=await call('cad_host_identity')
   sessions=await call('cad_sessions')
   print('MCP 握手成功，工具',len(names),'个。已安装模块',len(active),'个。')
   print('独立中望进程',ids['unpackaged_pids'],'，已绑定就绪会话',sum(i['state']=='ready' for i in sessions['sessions']))
   print('已找到模块快捷方式',len(ids['installed_shortcuts']),'个。')
   report=dict(tools=sorted(names),modules=mods,detected_shortcuts=list(ids['installed_shortcuts']),native_verified=False)
   if '--demo' in sys.argv:
    trials=[]
    for m,tool in [('VENT','vent_test'),('DALI','radiance_test')]:
     if not mods[m]['solver_present']:print(m,'跳过，未发现求解器');continue
     task=await call(tool)
     trials.append(task['job'])
    if not trials:raise RuntimeError('未发现可测试的本地求解器。')
    for _ in range(345):
     states=[await call('job_status',job_id=j) for j in trials]
     if all(x['state'] in ['done','error','timeout_unconfirmed'] for x in states):break
     await asyncio.sleep(2)
    report['demo']=states
    for x in states:print(x['module'],x['state'],x['folder'])
   filename='demo.local.json' if '--demo' in sys.argv else 'check.local.json'
   (ROOT/filename).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
   if 'demo' in report and any(x['state']!='done' for x in states): raise RuntimeError('算例未全部成功。查看对应任务的 solver.log。')
   print('检查记录',filename,'。未向 CAD 发送业务命令。')
if __name__=='__main__':asyncio.run(check())
