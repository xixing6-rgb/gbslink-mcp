"""Fixed IDs from the simplified Chinese 2025 OEM dialogs. No arbitrary title or field selectors."""
SETTINGS={
    'BECS':'LJ_GCSZ','BESI':'LJ_GCSZ','PHES':'LJ_GCSZ','BECH':'LJ_FH_GCSZ',
    'CEEB':'LJ_GCSZ','ITES':'LJ_GCSZ','TERA':'LJ_RD_GCSZ','SEDU':'LJ_GS_GCSZ',
    'BPV':'LJ_RZ_GCSZ','SPON':'LJ_SC_GCSZ',
}
REPORTS={
    'SUN':'LJ_RZ_RZBG','DALI':'LJ_CG_CGBG','VENT':'LJ_V_SWBG',
    'BECS':'LJ_JNBG','BESI':'LJ_BSBG','PHES':'LJ_BSBB','BECH':'LJ_FHLL',
    'CEEB':'LJ_BSBB','ITES':'LJ_V_DBBG','TERA':'LJ_RD_RDBG','SEDU':'LJ_ZS_ZSBG',
    'BPV':'LJ_RZ_GFBG','SPON':'LJ_SC_HMZP',
}
TITLES={m+'/工程设置':'工程设置' for m in SETTINGS}
TITLES['SEDU/工程设置']='工程信息设置'
PROFILES={}
def define(m,edits,combos,labels):
    PROFILES[m] = ({**{k:(v,'Edit') for k,v in edits.items()},**{k:(v,'ComboBox') for k,v in combos.items()}},labels)

for m in ('BECS','BESI','PHES','BECH','CEEB','ITES'):
    labels={10511:'工程名称',10513:'设计编号',207:'居住建筑',208:'公共建筑'}
    edits=dict(project=206,number=209,owner=211,designer=212)
    if m=='BECH':
        edits.update(wall_absorptance=217,roof_absorptance=218)
        labels={1216:'房间面积取值方法',1194:'自动提取指北针'}
    define(m,edits,dict(location=1088),labels)
define('TERA',dict(project=2043),dict(location=1007,standard=2053,wind=2060),{2059:'主导风向'})
define('SEDU',dict(project=1041),{},{})
define('BPV',dict(project=1399,owner=1401,designer=1408,number=1409),
       dict(location=1007),{1:'确  定',2:'取  消'})
define('SPON',dict(project=1047,owner=1048,designer=1049,number=1050),
       dict(location=1046),{1051:'居住区',1052:'非居住区'})

# Some OEM resources use IDC_STATIC (-1) on every caption. Verify each row
# against the corresponding editable field before even reading its value.
ROW_LABELS = {m+'/工程设置':dict(project='工程名称', owner='建设单位', designer='设计单位',
                                number='设计编号', location='地理位置') for m in ('BPV','SPON')}
