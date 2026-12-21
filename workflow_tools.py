from pathlib import Path
import bridge as b
import flows
import handoff as h


def register(server):
    @server.tool()
    def native_profile(module:str)->dict:
        """原生参数键、可用菜单与预期产物。按现场实际菜单挑选命令。"""
        return h.profile(module)

    @server.tool()
    def native_run(module:str,drawing:str,commands:list[str],scenario:str,parameters:dict[str,str],
                   launch:bool=False,execute:bool=False)->dict:
        """预览或启动受控原生流程。drawing 为 cases/模块 下副本。launch 允许启动模块，登录由用户完成。自动尝试连接、PING、按顺序执行白名单命令、收集新报告。空列表仅握手。参数是计划值，无法自动填写模态框。"""
        return flows.native_plan(module,drawing,commands,scenario,parameters,launch,execute)

    @server.tool()
    def workflow_status(run:str)->dict:
        """查询工作流及最新命令、卡点或输出。轮询无需重新提交。"""
        return flows.status(run)

    @server.tool()
    def workflow_stop(run:str)->dict:
        """停止后续派发。已提交的计算不会被强制中断。"""
        return flows.stop(run)

    @server.tool()
    def native_collect(run:str)->dict:
        """原生流程结束后再次收集延迟写出的报告，无需重算。"""
        a=flows.status(run)
        if a['mode']!='cad' or a['state'] not in ('no_report','command_blocked','session_lost'):
            raise ValueError('仅可重新扫描尚未捕获报告的原生任务')
        d=flows.location(run)
        flows.collect(d,b.read(d/'run.json'),a['plan'])
        return flows.status(run)

    @server.tool()
    def handoff_create(module:str,scenario:str,drawing:str,parameters:dict[str,str],cad_job:str='')->dict:
        """仅供原生卡点备用。按副本和已知参数生成中文操作单与独立回传文件夹。"""
        return h.create(module,scenario,drawing,parameters,cad_job)

    @server.tool()
    def handoff_status(task:str)->dict:
        """核对备用操作单、回传文件和归档一致性。"""
        return h.status(task)

    @server.tool()
    def handoff_return(task:str,actual:dict[str,str],report_file:str,metric:str,unit:str,reported:float,
                       reopened:float,location:str,operator_confirmed:bool=False,deviation:str='')->dict:
        """仅在操作员实际重开并确认后记录两次读数、位置、参数和报告。不会自动认证来源。"""
        return h.receive(task,actual,report_file,metric,unit,reported,reopened,location,operator_confirmed,deviation)

    @server.tool()
    def model_audit(model:str,export_dxf:bool=False,union_solids:bool=False)->dict:
        """预检 models 下米制 STL，可选将封闭障碍物取并集另存、导出 CAD 参考面。不能自动生成斯维尔语义对象。"""
        from geometry import audit
        return audit(model,export_dxf,union_solids)

    @server.tool()
    def project_sungrid(model:str,latitude:float=36,execute:bool=False)->dict:
        """Radiance 直接日照计算。models 内 JSON 三角面 base、canopy 和 points，单位米，+Y 北。"""
        import sungrid
        return sungrid.submit(model,latitude,execute)

    @server.tool()
    def study_run(kind:str,values:list[float],model:str='court.stl',latitude:float=36,execute:bool=False)->dict:
        """自动预检、求解、校核、对照出图和打包。VENT 给两个西风速度及 STL；DALI 给两个内置小院挑檐深度；SUNGRID 给空数组和工程 JSON。独立后端，非原生报告。"""
        return flows.study(kind,values,model,latitude,execute)

    @server.tool()
    def report_table(run:str,index:int=0,column:str='',unit:str='',basis:str='',relation:str='',limit:float=0)->dict:
        """从自动捕获的 CSV 预览列，指定数值列与单位后出图。可选给出判据来源、比较符 <= 或 >= 以及阈值。"""
        from figures import report
        return report(run,index,column,unit,basis,relation,limit)

    @server.tool()
    def sun_labels(drawing:str,csv_name:str)->dict:
        """读取 SUN 副本旁 GBSSUNCSV 导出的日照标注，保留加号原义未定，自动绘制分布图和频数图。"""
        from figures import labels
        import re,uuid
        dwg=h.case_path('SUN',drawing)
        if not re.fullmatch(re.escape(dwg.stem)+r'\.sun-[0-9a-f]{32}\.csv',csv_name):
            raise ValueError('需要与图纸同名的 .sun-编号.csv')
        f=dwg.parent/csv_name
        if f.resolve()!=f:raise ValueError('文件路径异常')
        result=labels(f,b.BASE/'exports'/uuid.uuid4().hex)
        return dict(result,drawing_sha256=h.digest(dwg))

    @server.tool()
    def workflow_render(run:str)->dict:
        """从本版已完成的独立求解任务重新校验、生成新图包。保留旧图，无需重算。"""
        import uuid
        from figures import render
        state=flows.status(run)
        if state['mode']!='offline_solver' or state['state'] not in ('figures_ready','error','worker_interrupted'):
            raise ValueError('请选择已经停止且有完整求解数据的独立工作流')
        jobs=state['jobs']
        if len(jobs)!=(1 if state['plan']['kind']=='SUNGRID' else 2):
            raise ValueError('工况不完整')
        dest=flows.location(run)/uuid.uuid4().hex
        dest.mkdir()
        return dict(outputs=render(dest,jobs),native_verified=False,
                    warnings=[w for jid in jobs for w in b.status(jid)['result'].get('warnings',[])])
