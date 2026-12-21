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
@server.tool()
def project_sungrid(model:str,latitude:float=36,execute:bool=False)->dict:
 """DALI 随附 Radiance 独立计算。models 内 JSON 三角面 base、canopy 和 points，单位米，+Y 北。默认仅预览，非 SUN 报告。"""
 from sungrid import submit
 return submit(model,latitude,execute)
@server.tool()
def drawing_rules(module:str='',rule_id:int=0,keyword:str='')->dict:
 """从 36 条展板绘图规则中按模块、编号及关键词查询取数、画法、核对及案例来源。"""
 from boards import rules
 return rules(module,rule_id,keyword)
@server.tool()
def native_artifacts(job_id:str)->dict:
 """按 CAD 任务号列出命令结束后待人工核验的候选文件及 SHA-256。"""
 from boards import artifacts
 return artifacts(job_id)
@server.tool()
def native_board(title:str,rule_id:int,panels:list[dict])->dict:
 """1–6 张 CAD 候选图片生成本地 HTML。每项含 job、sha256、label、conditions。保留原图与图例。"""
 from boards import cad_sheet
 return cad_sheet(title,rule_id,panels)
@server.tool()
def sungrid_board(job_id:str,title:str,notes:str,zone:dict|None=None)->dict:
 """从 project_sungrid 的已完成规则网格绘制对照云图、逐时阴影、曲线和表。可选圆形分区 name、x、y、r，单位米。"""
 from boards import solar_sheet
 return solar_sheet(job_id,title,notes,zone)
@server.tool()
def sun_native_board(job_id:str,sha256:str,title:str,conditions:str,grid_mm:int=1000)->dict:
 """SUN 区域分析工作图按 GBSSUNCSV 导出的原始标注分档绘图。必须填写实际工况、布局网格和文件摘要。"""
 from boards import sun_labels
 return sun_labels(job_id,sha256,title,conditions,grid_mm)
@server.tool()
def vent_site(model:str,wind_from:str='W',speed_m_s:float=4)->dict:
 """VENT 随附求解器场地测试，models 下封闭 STL，米制，水平 ±60 m、高度 -4 至 8 m，风向 W 或 E。"""
 return b.batch('VENT',speed=speed_m_s,model=model,site=True,wind_from=wind_from)
@server.tool()
def vent_board(job_id:str,title:str,section_y:float=0,notes:str="")->dict:
 """从收敛的 VENT 独立任务生成 1.5 m 风速切面、东西剖面、方向与面积分布。"""
 from vent_board import render
 return render(job_id,title,section_y,notes)
if __name__=='__main__':server.run(transport='stdio')
