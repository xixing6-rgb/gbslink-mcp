"""Build only fixed OpenFOAM dictionaries from trusted repository templates."""

from light_model import read_bytes, sha
from verify_package import ensure
from wind_prism_model import DIRECTIONS

TEMPLATES = {
    "0/k": "769bf76aa7215513f54606754b367c5adc810af885b30b5fcf9ccbdd602157f3",
    "0/p": "37b3095bd429806f223990aad4e411019449d36195cb9084062970115dcf9c34",
    "0/U": "8c79e8928ff390fb5670f5aa81a2cd1894afcf2268e2cba4a9ec176da14113d6",
    "0/nut": "80a6fc6aea67a3c3195580c929043b511ecf0cb12cfaa21f5ee8e64d74a5b6b3",
    "0/epsilon": "e7aab2bf313d00c0c339aaa36a557c1722d8b3a91cad7c1600f7b00ab7a27f4d",
    "constant/transportProperties": "1878c746acc184f2acadca5df888038e14f07c311056cb0bce05ef9b939e9164",
    "constant/turbulenceProperties": "f55eed583bb6da9810f267a4249275cac0e3538a2503cd81b902923d5dfe096d",
    "system/controlDict": "7574c0648e255fe2a772a104107f79cf04da1c803019ac3dd2ddc8fb25cb2b7f",
    "system/fvSolution": "6a00bb22e25e66cfd08af51e28787fe25930a1d7b93048bd5046d91262e132d7",
    "system/fvSchemes": "03af5db7f35c96f27297a45b60f9aea68c240a167329f48374346ecc8410c618",
}


def inputs(base, stream, speed, limit):
    dx, dy = DIRECTIONS[stream]
    inlet = f"({dx * speed:.12g} {dy * speed:.12g} 0)"
    files = {}
    for name, expected in TEMPLATES.items():
        src = base / "inputs" / name
        raw = read_bytes(src, src.parent, 50000).replace(b"\r\n", b"\n")
        ensure(sha(raw) == expected, "求解模板摘要不符，请从同一发行版恢复 inputs 目录")
        txt = raw.decode("ascii")
        if name == "0/k":
            txt = txt.replace("0.24", f"{0.24 * (speed / 4) ** 2:.12g}")
        if name == "0/epsilon":
            txt = txt.replace("0.02", f"{0.02 * (speed / 4) ** 3:.12g}")
        if name == "0/U":
            txt = txt.replace("(4 0 0)", inlet)
        if name == "system/controlDict":
            txt = (
                txt.replace("endTime 1000;", f"endTime {limit};")
                .replace("writeInterval 1000;", f"writeInterval {limit};")
                .replace("writePrecision  6;", "writePrecision  9;")
                .replace("runTimeModifiable true;", "runTimeModifiable false;")
                .replace("simpleFoam;", "porousSimpleFoam;")
            )
        if name == "system/fvSolution":
            txt = txt.replace("0.48;", "0.4;").replace("0.18;", "0.16;")
        files[name] = txt.encode("ascii")
    return files
