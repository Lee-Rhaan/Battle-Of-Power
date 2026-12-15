"""Offline, asset-free checks of the production combat compiler."""
from pathlib import Path
import runpy
import struct
import tempfile
import unittest

bop = runpy.run_path(str(Path(__file__).resolve().parents[1] / "optimize-native.py"))


class CombatTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.script = self.root / "moves.cns"

    def test_crossover_damage_and_recovery(self):
        def tune(key,body):
            return bop['bop_crossover_controller'](key,1000,'state','',body,{})
        for key,damage in dict(kratos=58,sung_jinwoo=52,sukuna_heian=55,
                               sukuna_shibuya=48,gojo=58,tanjiro=52,yoriichi=63).items():
            for kind in ('HitDef','Projectile'):
                out=tune(key,f'type = {kind}\ndamage = 100, 0\n')
                self.assertEqual(bop['_bop25_field'](out,'damage'),f'{damage}, 0')
            heal='type = LifeAdd\nvalue = 50\n'
            self.assertEqual(tune(key,heal),heal)
            self.assertIn('-180',tune(key,'type = TargetLifeAdd\nvalue = -900\n'))
        lock='type = HitDef\nground.hittime = 60\nair.hittime = var(12)\n'
        self.assertIn('45',tune('sung_jinwoo',lock))
        grab=lock+'p2stateno = 3000\n'
        self.assertEqual(tune('sung_jinwoo',grab),grab)

    def test_split_body_and_frame_overrides(self):
        action = """Clsn2Default: 3
Clsn2[0] = -4,-51,4,-34
Clsn2[1] = -6,-34,6,-16
Clsn2[2] = -5,0,5,-16
0,0,0,0,3
Clsn2: 2
Clsn2[0] = -4,-45,4,-1
Clsn2[1] = -6,-100,6,-90 ; detached effect
0,1,0,0,3
Clsn2: 0
0,2,0,0,3
0,3,0,0,3
"""
        self.assertEqual([h for _, h in bop["bop_idle_frames"](action)], [51, 44, None, 51])

    def test_linked_pixels_win_over_torso_and_padding(self):
        # A 50-pixel silhouette plus 10 transparent rows and a linked frame.
        data = bytearray(64 + 2*28)
        data[:12] = b"ElecbyteSpr\0"
        data[15] = 2
        struct.pack_into("<8I", data, 36, 64, 2, 0, 0, len(data), 60, 0, 0)
        for index, size in enumerate((60, 0)):
            struct.pack_into("<7HBBIIHH", data, 64 + 28*index,
                             0, index, 1, 60, 0, 0, 0, 0, 8, 0, size, 0, 0)
        (self.root / "test.sff").write_bytes(data + bytes(10) + bytes([1])*50)
        (self.root / "test.air").write_text(
            "[Begin Action 0]\nClsn2Default: 1\nClsn2[0]=-4,-30,4,-5\n0,1,0,0,5\n")
        (self.root / (self.root.name+".def")).write_text("[Info]\nlocalcoord=640,480\n")
        self.script.write_text("[Size]\nxscale=1.5\nyscale=2\nhead.pos=1,-20\n")
        refs = dict(sprite="test.sff", anim="test.air", cns=self.script.name)
        result = bop["bop50_scale"](self.root, refs, 67, exact=True)
        self.assertEqual(result["heightSources"]["pixels"], 1)
        self.assertEqual(result["bodyDisagreements"], 1)
        self.assertEqual(result["idleHeight320"], 50)
        self.assertEqual(result["canvasHeight320"], 60)
        self.assertEqual(result["after"], 67)
        self.assertEqual(result["newScale"], [2.01, 2.68])

    def test_street_charge_protects_native_and_generated_entries(self):
        body = "type = ChangeState\ntriggerall = power >= 1000\ntrigger1 = AILevel > 0 && Ctrl\nvalue = 3000\n"
        self.script.write_text("[Statedef -2]\n[State -2, native]\n"+body)
        files = [self.script]
        bop["bopstreet_charge"](self.root, files)
        self.assertNotIn("StateNo != 889990", self.script.read_text())
        item = {"universalEvidence": {"attack": True, "literalCost": 1000}}
        clone = bop["bop50_clone"]("ryu", "super", 3000, body, item)
        self.assertIn("Power >= 1000", clone)
        for gate in ("MoveType = H", "(MoveType = H) && Ctrl"):
            escape = body.replace("trigger1", "triggerall = "+gate+"\ntrigger1")
            self.assertIsNone(bop["bop50_clone"]("ryu", "super", 3000, escape, item))
        self.script.write_text(self.script.read_text().replace("[State -2, native]", clone+"[State -2, native]"))
        bop["bopstreet_protect_charge"](files)
        transitions = [body for _, _, state, _, _, body in bop["_bop25_blocks"](self.script.read_text())
                       if state == -2 and bop["_bop25_field"](body, "value") == "3000"]
        self.assertEqual(len(transitions), 2)
        for transition in transitions:
            self.assertIn("StateNo != 889990 || MoveType = H", transition)

    def test_charge_alone_fails_certification(self):
        profile = dict(charge=[889990], catalog=[], rankedRoutes=1)
        with self.assertRaisesRegex(ValueError, "offensive"):
            bop["bop50_certify"](self.root, {"ryu": profile}, {"ryu": {}})

    def test_ben_projectile_scale_and_offset(self):
        self.script.write_text("".join(
            f"[Statedef {state}]\nmovetype=A\n[State {state}]\ntype=Projectile\n"
            f"projanim={anim}\nprojscale=.7,.7\noffset=23,-23\n"
            for state, anim in bop["BOP_BEN_PROJECTILES"].items()))
        report = bop["bopscale_geometry"]([self.script], .5, "ben_ultimate_alien")
        self.assertEqual(report["projectiles"], 4)
        text = self.script.read_text()
        self.assertEqual(text.count("projscale=0.35, 0.35"), 4)
        self.assertEqual(text.count("projclsnscale = 0.35, 0.35"), 4)
        self.assertEqual(text.count("offset=11.5, -11.5"), 4)

    def test_beerus_collision_tracks_draw_windows(self):
        self.script.write_text("""[Statedef 1000]
[State 0]
type=Helper
stateno=1030
size.xscale=.4*Helper(999999),Fvar(16)
size.yscale=.4*Helper(999999),Fvar(16)
[Statedef 1030]
[State 0]
type=AngleDraw
trigger1=time < 50
scale=.1+time*.02,.1+time*.02
[State 0]
type=AngleDraw
trigger1=time > 50
scale=1,1.1
""")
        bop["bop_attack_scales"]([self.script], 1, "beerus")
        self.assertIn("ownclsnscale = 1", self.script.read_text())
        field = bop["_bop25_field"]
        states = [(field(b, "type"), field(b, "trigger1"), field(b, "scale"))
                  for _, _, n, k, _, b in bop["_bop25_blocks"](self.script.read_text())
                  if n == 1030 and k == "state"]
        self.assertEqual([r[0] for r in states], ["AngleDraw", "TransformClsn"]*2)
        self.assertEqual([r[1:] for r in states[::2]], [r[1:] for r in states[1::2]])


if __name__ == "__main__":
    unittest.main()
