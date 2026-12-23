"""End-to-end field readback using tiny, synthetic SIMPLE outputs."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from wind_prism_fields import DIM, field, logs, read, values


def raw_field(name):
    kind = "vector" if name == "U" else "scalar"
    cls = "volVectorField" if name == "U" else "surfaceScalarField" if name == "phi" else "volScalarField"
    rows = "(1 0 0)\n(2 0 0)" if name == "U" else "1\n2"
    text = (
        f"class {cls};\nobject {name};\ndimensions [{DIM[name]} 0 0 0 0];\n"
        f"internalField nonuniform List<{kind}>\n2\n(\n{rows}\n)\n;\nboundaryField\n{{\n"
    )
    for key, flux in [("inlet", -145152), ("outlet", 145152), ("far", 0), ("walls", 0)]:
        value = f"nonuniform List<scalar>\n1\n(\n{flux}\n)" if flux else "uniform 0"
        text += f"{key}\n{{\ntype calculated;\nvalue {value};\n}}\n"
    return (text + "}\n// ***** //\n").encode()


CONT = "time step continuity errors : sum local = 1e-6, global = 0, cumulative = 0\n"


def log(c1=CONT, c2=CONT):
    raw = ""
    for i, cont in enumerate((c1, c2), 1):
        raw += f"Time = {i}\n"
        for name in ("Ux", "Uy", "Uz", "p", "epsilon", "k"):
            raw += (
                f"GAMG: Solving for {name}, Initial residual = 1e-5, "
                "Final residual = 1e-6, No Iterations 2\n"
            )
        raw += cont
    return (raw + "SIMPLE solution converged in 2 iterations\nEnd\n").encode()


class Fields(unittest.TestCase):
    def setUp(self):
        self.case = Path(self.enterContext(TemporaryDirectory())).resolve()
        (self.case / "2").mkdir()
        (self.case / "solver.log").write_bytes(log())
        for name in DIM:
            (self.case / "2" / name).write_bytes(raw_field(name))
        self.meta = dict(cells=2, internal_faces=2, patches={"inlet": 1, "outlet": 1})

    def read(self):
        return read(self.case, 2, self.meta, 4.0)

    def test_accepted(self):
        result, sources, data = self.read()
        self.assertTrue(result["accepted"])
        self.assertEqual(result["inlet_m3_s"], 145152)
        self.assertEqual(data["U"].shape, (2, 3))
        self.assertEqual(len(sources), 7)

    def test_equal_row_count_wrong_iteration(self):
        for raw in (
            log("", CONT * 2),
            log(CONT * 2, ""),
            CONT.encode() + log("", CONT),
            log(CONT, "") + CONT.encode(),
        ):
            with self.assertRaises(ValueError):
                logs(raw, 2)

    def test_missing_patches_and_truncation(self):
        for name in DIM:
            raw = raw_field(name)
            for invalid in (raw[: raw.rfind(b"}")], raw + b"broken", raw.replace(b"walls", b"newName")):
                with self.assertRaises(ValueError):
                    field(invalid, name, 2)
            field(raw.replace(b"\n", b"\r\n"), name, 2)

    def test_unbalanced_or_shifted_vectors(self):
        for raw in (b"1( 2 3)\n", b"(1 2 )3\n", b"(1 2 3)\n4( 5 6)\n", b"(1 2 3.0x)\n"):
            with self.assertRaises(ValueError):
                values(raw, raw.count(b"\n"), True)

    def test_mass_imbalance_is_diagnostic(self):
        f = self.case / "2/phi"
        f.write_bytes(f.read_bytes().replace(b"\n145152\n", b"\n143000\n"))
        self.assertFalse(self.read()[0]["accepted"])

    def test_reversed_inlet_rejected(self):
        f = self.case / "2/phi"
        f.write_bytes(f.read_bytes().replace(b"-145152", b"145152"))
        with self.assertRaises(ValueError):
            self.read()

    def test_solver_end_without_convergence(self):
        f = self.case / "solver.log"
        f.write_bytes(log().replace(b"SIMPLE solution converged in 2 iterations", b""))
        self.assertFalse(self.read()[0]["accepted"])

    def test_nonfinite_or_negative(self):
        for value in (b"1e999", b"-1"):
            (self.case / "2/k").write_bytes(raw_field("k").replace(b"\n1\n2\n", b"\n" + value + b"\n2\n"))
            with self.assertRaises(ValueError):
                self.read()
