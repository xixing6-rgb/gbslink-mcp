import bridge as b
from mcp.server.mcpserver import MCPServer
server=MCPServer('GBSLink',log_level='WARNING')
@server.tool()
def suite_modules()->dict:
 """列出本机斯维尔 2025 的模块。菜单存在不代表原生计算已通过。"""
 return b.inventory()
@server.tool()
def module_info(module:str)->dict:
 """获取模块的命令清单、绑定方式和案例。"""
 m=b.module(module)
 return dict(module=m,bind='GBS'+m,**b.CAT[m])
@server.tool()
def sample_copies(module:str)->dict:
 """准备本地案例副本并返回可在对应模块中打开的路径，保留已有副本。"""
 return {'dwg':b.prepare(module)}
@server.tool()
def cad_sessions()->dict:
 """仅查询手动绑定此插件的 CAD 工程副本，不控制鼠标。"""
 return {'sessions':b.sessions()}
@server.tool()
def cad_host_identity()->dict:
 """只读核对本机中望 OEM 进程的 Windows 应用包和应用标识，避免反复启动同类窗口。"""
 from host_identity import scan_cad
 return scan_cad()
@server.tool()
def cad_action(session_id:str,command:str,execute:bool=False)->dict:
 """默认预览。仅给已明确绑定的工程发送单条模块白名单菜单命令，或用 PING 测试。可能弹出原生参数窗口。"""
 return b.submit(session_id,command,execute)
@server.tool()
def job_status(job_id:str)->dict:
 """查询离线求解状态，或 CAD 事件回执与同目录新成果线索。"""
 return b.status(job_id)
@server.tool()
def vent_test(speed_m_s:float=4,model:str='court.stl')->dict:
 """本机 VENT 后端小院测试。西风 0.5–12 m/s，models 下封闭 STL，单位米，水平各 ±15，最高 6 m。无 CAD 报告。"""
 return b.batch('VENT',speed=speed_m_s,model=model)
@server.tool()
def radiance_test(depth_m:float=1.5,latitude:float=36)->dict:
 """DALI 附带 Radiance 运行固定小院的夏冬直晒和均匀天空采光示例。非 SUN 或 DALI 原生报告。"""
 return b.batch('DALI',depth=depth_m,latitude=latitude)
if __name__=='__main__':server.run(transport='stdio')
