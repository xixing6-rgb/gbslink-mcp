import bridge as b
import flows
import handoff as h
from tool_validation import explain


def register(server):
    @server.tool()
    @explain
    def native_history(module:str="",drawing:str="",kind:str="all",view:str="all",
                       limit:int=20,offset:int=0,related:str="")->dict:
        """只读找回本机任务号。kind 可选 report、dxf、parameters、wind_batch、project_wind、daylight、artifact、pdf、images、tables、pv_excel、cad、chart、workflow、delivery 或 all。view 可选 attention、active、candidate 或 all。drawing 需指定模块，按副本路径及可用摘要筛选。related 查来源和派生成果。candidate 需另经 native_delivery 预览核实。"""
        import native_history as history
        return history.search(module,drawing,kind,view,limit,offset,related)

    @server.tool()
    @explain
    def native_delivery(runs:list[str],title:str="本机成果核对",execute:bool=False,expected_plan_sha256:str="",
                        include_table_text:bool=False)->dict:
        """按本机回执生成离线 HTML、清单与 ZIP。传 1 至 32 个报告、PDF、候选成果 run、CAD 导出 job_id 或图表 export_id。include_table_text=true 会在首页显示选中的 Word 表格原文。默认预览。执行可带 expected_plan_sha256 核对选择。不启动 CAD 或上传文件。"""
        from delivery import create
        return create(runs,title,execute,expected_plan_sha256,include_table_text)

    @server.tool()
    @explain
    def native_delivery_check(run:str="",expected_sha256:str="",received_zip:str="")->dict:
        """传 run 复核本机归档与目录，或传 received_zip 核对 incoming 中收到的 ZIP 文件名。expected_sha256 接受预先保存的 zip_sha256。不会解压、执行或重算。"""
        from delivery import check
        return check(run,expected_sha256,received_zip)

    @server.tool()
    @explain
    def native_doctor(module:str="",drawing:str="")->dict:
        """只读诊断安装、模块进程与包身份、登录阻塞、组件、窗口及绑定。可指定模块及 cases 内 DWG，不启动 CAD。"""
        from cad_runtime import doctor
        return doctor(module,drawing,probe=True)

    @server.tool()
    def native_profile(module:str)->dict:
        """原生参数键、可用菜单与预期产物。按现场实际菜单挑选命令。"""
        import native_params
        return dict(h.profile(module), automation=native_params.capabilities(module))

    @server.tool()
    @explain
    def native_dxf_compat(job_id:str,execute:bool=False,expected_sha256:str="")->dict:
        """指定已完成的 GBSDXF 任务号。用同一就绪会话另存 AC1024，原图保持打开。同意生成兼容副本后传预览的 source_sha256 给 expected_sha256。只支持已验证的 AC1027。"""
        import native_dxf
        return native_dxf.submit(job_id,execute,expected_sha256)

    @server.tool()
    @explain
    def native_dxf_status(run:str)->dict:
        """复核 AC1024 兼容副本及中望回执，不派发新命令。核对表项、对象、实体段和块段，保留版本差别。"""
        import native_dxf
        return native_dxf.status(run)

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
    @explain
    def project_wind(model:str,wind_from:str="W",speed_m_s:float=4,preset:str="screen",iteration_cap:int=1800,
                     section_y_m:float=0,execute:bool=False,expected_sha256:str="")->dict:
        """工程风场。预检 models 下 GBSLink.wind/1、网格和测点。传预览的 input_sha256 给 expected_sha256 并 execute=true 启动。来流 W/E/N/S，网格 screen/refine/detail，统一不透风挡片对照。VENT 随附求解器独立运行，无 CAD 报告。"""
        from wind_prism_job import submit
        return submit(model,wind_from,speed_m_s,preset,iteration_cap,section_y_m,execute,expected_sha256)

    @server.tool()
    @explain
    def project_wind_status(job_id:str)->dict:
        """读工程风场进度和迭代步。完工后核对原始文件、网格与回执。diagnostic 表示有工况未通过收敛或流量检查。"""
        from wind_prism_job import status
        return status(job_id)

    @server.tool()
    @explain
    def project_wind_resume(job_id:str,execute:bool=False,expected_sha256:str="")->dict:
        """仅续算已退出或报错的工程风场。复查已完成的方案、网格、原始场与求解器后新建任务，重算中断的方案。"""
        from wind_prism_job import resume
        return resume(job_id,execute,expected_sha256)

    @server.tool()
    @explain
    def project_wind_board(job_id:str,compare_with:str="")->dict:
        """工程风场独立复算出图。逐场重读，输出平面、剖面、分区、残差和 CSV。可传另一精度档任务复核网格敏感性。未通过的任务仅导出诊断。"""
        from wind_prism_review import board
        return board(job_id,compare_with)

    @server.tool()
    @explain
    def project_daylight(model:str,latitude:float=36,target_pct:float=2,preset:str="study",
                         execute:bool=False,expected_sha256:str="")->dict:
        """预检 models 下 GBSLink.daylight/1 工程 JSON。确认后传预览摘要及 execute=true。DALI 附带 Radiance 独立试算阴天室内采光和可选室外直晒。精度 preview、study、fine、deep 或 audit。无 CAD 或规范结论。"""
        from light_study import submit
        return submit(model,latitude,target_pct,preset,execute,expected_sha256)

    @server.tool()
    @explain
    def project_daylight_status(job_id:str)->dict:
        """查询工程采光试算阶段、完成数和分区结果。完成后重新读取原模型、室外参照、逐点通道与逐时交点标记。"""
        from light_study import status
        return status(job_id)

    @server.tool()
    @explain
    def project_daylight_resume(job_id:str,execute:bool=False,expected_sha256:str="")->dict:
        """仅对已中断的独立工程采光试算预检或新建任务。复核原始模型、求解器和完整方案摘要，重算未完成方案。"""
        from light_study import resume
        return resume(job_id,execute,expected_sha256)

    @server.tool()
    @explain
    def project_daylight_board(job_id:str,compare_with:str="")->dict:
        """复读已完成独立试算，输出室内采光图、室外直晒图和逐点 CSV。可按另一任务号核验采样敏感性。用 export_id 打包。"""
        from light_review import board
        return board(job_id,compare_with)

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
    def sun_labels(drawing:str,csv_name:str,group:int=0,sha256:str="")->dict:
        """读取 SUN 的 GBSSUNCSV 标注。默认分组对照完全重合的等序网格，不推测工况。手动选一组时传从 1 开始的 group 和完整源表 sha256。ambiguous_grid 只保留源表。"""
        from figures import labels
        import re,uuid
        dwg=h.case_path('SUN',drawing)
        if not re.fullmatch(re.escape(dwg.stem)+r'\.sun-[0-9a-f]{32}\.csv',csv_name):
            raise ValueError('需要与图纸同名的 .sun-编号.csv')
        f=dwg.parent/csv_name
        if f.resolve()!=f:raise ValueError('文件路径异常')
        return labels(f,b.BASE/'exports'/uuid.uuid4().hex,group,sha256,dwg)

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

    @server.tool()
    @explain
    def native_parameters(drawing:str,values:dict[str,str],dialog:str='日照标准',
                          mode:str='preview',expected:dict[str,str]|None=None,region_mm:list[int]|None=None)->dict:
        """经原生参数框读写当前 cases 副本。preview 预览，read 读后取消，test 填写读回后取消，apply 确认后重开核对。roundtrip 提交后复核并恢复。SUN 可选 region_mm 矩形，按全部遮挡物在工作副本生成新标注。VENT 参数设置用 submit 启动本地风场计算。三种正式写入须给现值 expected，可能影响共享标准。登录由使用者完成。"""
        import native_params
        return native_params.operate(dialog,drawing,values,mode,expected,region_mm)

    @server.tool()
    @explain
    def native_wind_runtime(execute:bool=False)->dict:
        """预检本机 VENT 稳态程序与运行库。execute=true 分别在安装位置和独立临时目录以 -help 检查四个程序的启动。只用固定路径和程序，不运行算例脚本，不改全局 PATH。"""
        from vent_runtime import diagnostic
        return diagnostic(execute)

    @server.tool()
    @explain
    def native_wind_batch(run:str,execute:bool=False,iteration_cap:int=0,section_z_m:float|None=None,
                          export_csv:bool=True,export_board:bool=True,expected_plan_sha256:str="")->dict:
        """从 VENT 参数提交任务 run 逐季复算所有已结束且零网格的稳态工况。原队列不写回，不生成原生 Word。默认预览，执行后请用返回的批次 run 查询 native_wind_batch_status。已有记录仅核对，原始输入变化时停止。"""
        from wind_batch import batch
        return batch(run,execute,iteration_cap,section_z_m,export_csv,export_board,expected_plan_sha256)

    @server.tool()
    @explain
    def native_wind_resume(run:str,execute:bool=False,expected_plan_sha256:str="")->dict:
        """按中断或出图失败批次编号预览恢复。出图失败仅复核和重导，不再求解。确认旧进程退出且没有正步场后，在新目录从头复算该季并复用已完成工况。执行需传本次预览的 plan_sha256。保留中断记录，仍用 native_wind_batch_status 查询新批次。"""
        from wind_resume import resume
        return resume(run,execute,expected_plan_sha256)

    @server.tool()
    @explain
    def native_wind_batch_status(run:str)->dict:
        """查通风复算批次编号，查看当前步骤、迭代、网格及导出编号。导出后重新核对源文件与输出，交付使用返回的 export_id。"""
        from wind_batch import status
        return status(run)

    @server.tool()
    @explain
    def native_wind_status(run:str,include_recovery:bool=False,export_csv:bool=False,export_board:bool=False,
                           iteration_cap:int=0,section_z_m:float|None=None,case:str='')->dict:
        """核验 VENT 队列与 U/p 场。include_recovery 核对复跑日志、网格及 U/p 数量，有完整网格记录时一并导出过程警告和末次坏面数。case 可指定本次提交中的单一工况，默认整组。iteration_cap 选择已有独立对照。section_z_m 指求解坐标的绝对 Z 米值，核对各季同标高的速度、运动压力和截面面积，可导出 CSV 与图。此操作不会启动计算。"""
        if case or include_recovery or export_csv or export_board or iteration_cap or section_z_m is not None:
            from wind_quality import diagnose
            return diagnose(run, export_csv, export_board, iteration_cap, section_z_m, selected_case=case)
        import vent_native
        return vent_native.status(run)

    @server.tool()
    @explain
    def native_wind_recover(run:str,case:str,execute:bool=False,iteration_cap:int=0)->dict:
        """本机 VENT 队列结束且零网格时在副本复跑。仅可信测试图。若复跑达到原上限且未声明收敛，可另用 iteration_cap 整数设置更高上限，在相同网格上从零做独立对照。默认预览，再次调用查询。"""
        import vent_native
        return vent_native.recover(run,case,execute,iteration_cap)

    @server.tool()
    @explain
    def native_case_copy(module:str,drawing:str,case_id:str,companions:list[str]|None=None,
                         preserve_name:bool=False,execute:bool=False,expected_plan_sha256:str="")->dict:
        """从 cases/模块 内 DWG 新建无旧结果的独立工作目录。case_id 取短英文代号。companions 可点名同目录输入数据。默认改用新图名，可指定 preserve_name。先预览，再带 plan_sha256 确认。将返回的 drawing 传给 native_prepare。"""
        from native_case import freeze
        return freeze(module,drawing,case_id,companions,preserve_name,execute,expected_plan_sha256)

    @server.tool()
    @explain
    def native_prepare(module:str,drawing:str,execute:bool=False,ignore_missing_shx:bool=False,
                       after_report:str="",after_artifact:str="",activate_existing:bool=False,
                       expected_sha256:str="")->dict:
        """activate_existing=true 只从未改动的空白图切回唯一已打开的指定副本，执行时用 expected_sha256 回传 drawing_sha256。默认在空白会话打开目标副本，或用同模块已结束的 after_report 报告号或 after_artifact 命令扫描号加开新标签。上图须仍在同宿主活跃且空闲，新图须异名、不同目录，保留旧标签。ignore_missing_shx 只对本次打开跳过缺失字体，可能丢失文字或符号。"""
        import native_params
        return native_params.prepare(module,drawing,execute,ignore_missing_shx,after_report,after_artifact,activate_existing,expected_sha256)

    @server.tool()
    def native_artifact_scan(module:str,drawing:str,kinds:str="all",command:str="",execute:bool=False,timeout_s:int=300)->dict:
        """扫描或执行白名单原生命令并核验 CAD、PDF、图片及数据成果。默认预览，不接收任意路径或任意命令。"""
        import artifact_tools
        return artifact_tools.start(module,drawing,kinds,command,execute,timeout_s)

    @server.tool()
    @explain
    def native_report_images(run:str,numbers:list[int]|None=None,min_side_px:int=0,
                             expected_word_sha256:str="",execute:bool=False)->dict:
        """预览或按原字节提取已核验 Word 正文内嵌 PNG、JPEG、BMP。run 是原生文稿或 WPS 转换任务号。可按序号或短边像素过滤。报告原图可用 export_id 一同交付。"""
        from report_images import export
        return export(run,numbers,min_side_px,expected_word_sha256,execute)

    @server.tool()
    @explain
    def native_report_tables(run:str,numbers:list[int]|None=None,layout:str="cells",
                             expected_word_sha256:str="",preview_rows:int=0,execute:bool=False)->dict:
        """核对原生报告或 WPS 转换任务的 Word 正文表格。默认只返回表号和统计。指定 1 至 5 张表并设 preview_rows=1 至 5 可查看文字。execute=true 导出 CSV，cells 保留单元格和合并坐标，grid 每表一份。用 export_id 归档。"""
        from report_tables import export
        return export(run,numbers,layout,expected_word_sha256,preview_rows,execute)

    @server.tool()
    @explain
    def native_pdf_export(module:str,drawing:str,execute:bool=False,report_run:str="")->dict:
        """将副本中唯一的 Word 或指定任务的 Word 经 WPS 转成 PDF，检查页数和尺寸。SEDU 已知的两张超宽沿线图仅在转换副本调整显示尺寸，并查验昼夜图的页内矢量。原稿不变。"""
        import artifact_tools
        return artifact_tools.export_pdf(module,drawing,execute,report_run)

    @server.tool()
    @explain
    def native_artifact_collect(run:str)->dict:
        """复查 native_artifact_scan 或 native_pdf_export 的延迟文件，保留原记录，不重算或重发命令。"""
        import artifact_tools
        return artifact_tools.recollect(run)

    @server.tool()
    @explain
    def native_sponge_analysis(report_run:str,export_csv:bool=False,export_board:bool=False)->dict:
        """逐项核对 SPON 海绵专篇正文、分区容积、设施和五项指标，分列汇总表与计算表，保留数值冲突。可导出 3 份 CSV 和 2 张 SVG/PNG。只读已生成报告，不重算或判定达标。"""
        from sponge_review import analysis
        return analysis(report_run,export_csv,export_board)

    @server.tool()
    @explain
    def native_sun_analysis(report_run:str,export_csv:bool=False,export_board:bool=False,
                            include_table_details:bool=False)->dict:
        """用 SUN 本机三次选表回执复核 Word 和 CAD 既有日照数据，不重算。可导出分栋、时数、遮挡关系 CSV 和两张展板。include_table_details 另附图内三表的文字与句柄，含工程名。原表比例和复算值分列。"""
        from sun_review import analysis
        return analysis(report_run,export_csv,export_board,include_table_details)

    @server.tool()
    @explain
    def native_noise_analysis(report_run:str,export_csv:bool=False,export_board:bool=False,
                              include_native_data:bool=False)->dict:
        """复核 SEDU 联合计算的昼夜沿线值、场地网格、原图与 Word。可导出逐点、逐栋 CSV 及同色标展板。include_native_data 另附原始 XML、昼夜 BMP 和三张 WMF，含模型坐标和名称。只读源文件，不启动 CAD。"""
        from noise_report import analysis
        return analysis(report_run,export_csv,export_board,include_native_data)

    @server.tool()
    @explain
    def native_carbon_analysis(report_run:str,export_csv:bool=False,export_board:bool=False,
                               include_native_data:bool=False)->dict:
        """复核 CEEB 的 Word、ESR 与 NR。需本机联合计算回执。公建用设计与参照双组数据，住宅支持全生命周期、可再生能源或能耗单份报告。导出 CSV、展板 SVG 和 PNG。include_native_data 另附两份或四份原始文件，可能含工程信息。不启动 CAD。"""
        from carbon_report import analysis
        return analysis(report_run,export_csv,export_board,include_native_data)

    @server.tool()
    @explain
    def native_carbon_resume(run:str,execute:bool=False)->dict:
        """仅接续 15 分钟内 CEEB 的 LJ_TPJS 成果探测中断，原副本已显示结果时，核对两组数据。默认预览，执行只关闭已核实的只读结果页，不重发 CAD 命令。"""
        from native_carbon import resume_result
        return resume_result(run,execute)

    @server.tool()
    @explain
    def native_artifact_status(run:str)->dict:
        """查询成果扫描任务，不重发 CAD 命令。"""
        import artifact_tools
        return artifact_tools.status(run)

    @server.tool()
    @explain
    def native_report(module:str,drawing:str,execute:bool=False,calculate:bool=False,
                      report_format:str="auto",weather_site:str="",export_despite_pv_warning:bool=False,
                      sponge_overview:dict[str,str]|None=None,noise_area_m2:int=0,
                      sun_overview:dict[str,str]|None=None,ceeb_book:str="")->dict:
        """异步请求原生报告。预览 route 核对菜单。SUN 仅支持图内三张既有日照统计表，按图名填写项目，sun_overview 可另外核对工程名和补填地址，不做新计算。SEDU 联合计算需指定 noise_area_m2 核对原图计算范围（将窗口显示的万㎡换算为整百㎡），仅支持 20 米平面精算样例。CEEB 新计算要求全新副本。默认公共建筑快速计算后用 LJ_TPBG，住宅请显式传 calculate=true 和 ceeb_book 选择 lifecycle、renewable 或 energy，保留原标准和全部四项。PHES 需计算，ITES 可选全图计算。BECH 支持 excel 和 word。BPV 精算需空白结果目录与 weather_site。低收益警告默认停止，保留警告出报告须显式传 export_despite_pv_warning。SPON 的 sponge_overview 仅补齐已确认的空白资料，预览可查字段，已有值不同会停止。"""
        import native_report as reports
        return reports.start(module,drawing,execute,calculate,report_format,weather_site,export_despite_pv_warning,sponge_overview,noise_area_m2,sun_overview,ceeb_book)

    @server.tool()
    @explain
    def native_annual_load(drawing:str,filename:str="",report_run:str="",export_csv:bool=False,export_board:bool=False)->dict:
        """复核 BECH 逐时 Excel 的时间、单位、全年数据和月统计。输入同目录工作簿或原生报告任务号。可另存两份 CSV 和月耗量、峰值日与逐时分布图（SVG，有微软雅黑时另出 PNG）。"""
        import native_excel
        return native_excel.annual(drawing,filename,report_run,export_csv,export_board)

    @server.tool()
    @explain
    def native_pv_excel(run:str,origin_run:str="",execute:bool=False,expected_plan_sha256:str="",
                        include_native_data:bool=False)->dict:
        """从原生 BPV Word 任务绑定新建的六表 XLS 工作簿，核对原始文件、12 个月、25 年及两组电价，另存副本和图表。恢复过经济导出时 origin_run 填原精算号。默认不打包原始数据，显式选择可一并收取两份 XML、CSV 与四张原图。先预览，再传 plan_sha256。"""
        from pv_excel_export import bounded
        return bounded(run,origin_run,execute,expected_plan_sha256,include_native_data)

    @server.tool()
    @explain
    def native_pv_resume(run:str,execute:bool=False,expected_plan_sha256:str="")->dict:
        """BPV 精算中断后，仅对原经济窗口补请求一次导出。须核对原图、参数及预览 plan_sha256。保留旧回执，不再计算，不确认 Excel 或报告。"""
        from pv_resume import resume
        return resume(run,execute,expected_plan_sha256)

    @server.tool()
    @explain
    def native_pv_yield(drawing:str,report_run:str="",export_csv:bool=False,export_board:bool=False)->dict:
        """核对 BPV 逐时发电、月总量和衰减。传 report_run 可与已核验 Word 的容量、月表和两张逐年表交叉检查。export_csv 可另存逐时、逐月及已对照的明细表。无需重新计算。"""
        import native_pv
        return native_pv.yield_summary(drawing,report_run,export_csv,export_board)

    @server.tool()
    @explain
    def native_report_release(runs:list[str],execute:bool=False,expected_plan_sha256:str="")->dict:
        """可选整理 1 至 8 份已确认导出的 DOCX。只关闭本次计算期间新开的 WPS 独占、后台且已保存的原件。先预览选中和跳过的编号，执行需回传 plan_sha256。保留未保存的文稿、表格和应用程序。"""
        from report_release import request
        return request(runs,execute,expected_plan_sha256)

    @server.tool()
    @explain
    def native_report_status(run:str,inspect_files:bool=False)->dict:
        """查询报告步骤和轮询状态，不重发。inspect_files 只统计已结束任务与工作图目录的同格式文稿，不接管迟到文稿或改变结论。"""
        import native_report as reports
        return reports.status(run,inspect_files)
