//go:build js && wasm

package main

import (
	"encoding/binary"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
)

// The sprite directory contains group, number, width and height
// from the installed archive. A missing id must behave like a missing sprite.
func duelSprites(t *testing.T, def string, c *Char) {
	gi := c.gi()
	data, err := os.ReadFile(filepath.Join(filepath.Dir(def), ".bop-sprites"))
	if err != nil || len(data) == 0 || len(data)%8 != 0 {
		t.Fatal("invalid sprite directory", def, err)
	}
	for len(data) > 0 {
		g, n := binary.LittleEndian.Uint16(data), binary.LittleEndian.Uint16(data[2:])
		size := [2]uint16{binary.LittleEndian.Uint16(data[4:]), binary.LittleEndian.Uint16(data[6:])}
		gi.sff.sprites[[2]uint16{g, n}] = &Sprite{Group: g, Number: n, Size: size}
		data = data[8:]
	}
}

type duelDraw struct {
	state, anim, group, number int32
	owner                      int
	hidden                     bool
}

// Use the same hit-pause backup as Char.cueDraw. Deliberately distinguish
// missing frames, AIR's -1 sentinel and explicit AssertSpecial invisibility.
// Helpers, flashes and alternate layers can legitimately cover the root.
func duelDrawing(c *Char) duelDraw {
	d := duelDraw{c.ss.no, c.animNo, -2, -2, c.ss.sb.playerNo, c.asf(ASF_invisible)}
	a := c.anim
	if a == nil {
		return d
	}
	if c.animNo >= 0 && a.spr == nil && c.animBackup != nil {
		a = c.animBackup
	}
	if a.spr != nil {
		d.group, d.number = int32(a.spr.Group), int32(a.spr.Number)
	} else if a.drawidx >= 0 && int(a.drawidx) < len(a.frames) {
		f := a.frames[a.drawidx]
		if f.Group == -1 || f.Number == -1 {
			d.group, d.number = -1, -1
		}
	}
	return d
}

func (d *duelDraw) observe(c *Char, tick, side int) {
	now := duelDrawing(c)
	// Sample missing images every tick. A replacement helper could itself
	// disappear even without a change in the captured character's state.
	if tick != 0 && now == *d && now.group != -2 {
		return
	}
	fmt.Println("DRAW", tick, side, now.state, now.anim, now.group, now.number, now.owner, now.hidden)
	*d = now
	if now.group != -2 || now.owner == side || now.owner < 0 || now.owner >= len(sys.chars) {
		return
	}
	for _, h := range sys.chars[now.owner] {
		if h == nil || h.helperIndex <= 0 || h.csf(CSF_destroy) || h.asf(ASF_invisible) {
			continue
		}
		if h.anim != nil && h.anim.spr != nil {
			fmt.Println("LAYER", tick, side, h.ss.no, h.animNo, h.anim.spr.Group, h.anim.spr.Number)
		}
	}
}

// Each duel runs in a new WASM instance. Retain the real AIR timings,
// collision boxes, scripts and commands. Textureless sprites let animation,
// projectile and effect clocks run without a graphics or audio device.
func duelLoad(t *testing.T, key string, i int) *Char {
	c := newChar(i, 0)
	sys.chars[i] = []*Char{c}
	c.id = int32(i + 56)
	c.teamside = i
	c.facing = float32(1 - 2*i)
	sys.charList.add(c)
	def := filepath.Join(os.Getenv("BOP_CHAR_ROOT"), key, key+".def")
	if err := c.load(def); err != nil {
		t.Fatal(err)
	}
	gi := c.gi()
	gi.palno = 1
	duelSprites(t, def, c)
	sys.fightScreen.actions[i] = newFightScreenAction()
	sys.fightScreen.combos[i] = newFightScreenCombo()
	sys.fightScreen.scores[i] = newFightScreenScore()
	states, err := newCharCompiler().Compile(i, def, gi.constants)
	if err != nil {
		t.Fatal(err)
	}
	gi.states = states
	c.setAILevel(8)
	c.life = c.lifeMax
	c.redLife = c.life
	c.guardPoints = c.guardPointsMax
	c.dizzyPoints = c.dizzyPointsMax
	c.posReset()
	c.clearState()
	c.prepareNextRound()
	fmt.Println("LOAD", key, c.life, c.powerMax, c.localscl, c.pos, c.facing, len(gi.animTable.anims), len(states))
	return c
}

// Follow System.action order. Skip round UI and GPU work. Both players,
// all helpers and projectiles advance together through collisions and pauses.
func duelFrame(s *System) {
	s.tickCount++
	s.tickCountF = float32(s.tickCount)
	s.nextAddTime = 1
	s.cam.ResetTracking()
	if s.supertime > 0 {
		s.supertime--
	} else if s.pausetime > 0 {
		s.pausetime--
	}
	if s.supertimebuffer < 0 {
		s.supertime = ^s.supertimebuffer
		s.supertimebuffer = 0
	}
	if s.pausetimebuffer < 0 {
		s.pausetime = ^s.pausetimebuffer
		s.pausetimebuffer = 0
	}
	if s.supertime <= 0 && s.pausetime <= 0 {
		s.specialFlag = 0
	} else {
		s.specialFlag &= GSF_nokoslow | GSF_timerfreeze
	}
	s.charList.action()
	s.allPalFX.step()
	s.bgPalFX.step()
	s.envShake.update()
	s.zoom.update()
	for i, p := range s.chars[:2] {
		if p[0].ss.moveType != MT_H {
			s.fightScreen.combos[1-i].trueHits = 0
		}
	}
	s.charUpdate()
	s.globalCollision()
	s.globalTick()
	bop29Tick(s)
	duelCamera(s)
}

func duelCamera(s *System) {
	x, y, z := s.cam.action(s.cam.Pos[0], s.cam.Pos[1], s.cam.Scale/s.cam.BaseScale(), s.supertime > 0 || s.pausetime > 0)
	s.cam.Update(z, x, y)
	s.xmin = s.cam.ScreenPos[0] + s.cam.Offset[0] + s.screenleft()
	s.xmax = s.cam.ScreenPos[0] + s.cam.Offset[0] + float32(s.gameWidth)/s.cam.Scale - s.screenright()
	s.charList.xScreenBound()
	s.clearSpriteData()
	for _, group := range s.projs {
		for _, p := range group {
			p.cueDraw()
		}
	}
	s.charList.cueDraw()
	s.explodUpdate()
	s.charTextsUpdate()
}

func duelInit() {
	s := &sys
	s.resetGblEffect()
	bop29Reset()
	cfg := &s.cfg.Config
	cfg.HelperMax = 56
	cfg.ProjectileMax = 256
	cfg.ExplodMax = 512
	cfg.PaletteMax = 100
	cfg.AfterImageMax = 512
	cfg.ZoomActive = true
	cfg.TextMax = 128
	s.fightScreen.sff = newSff()
	s.fightScreen.snd = newSnd()
	s.fightScreen.animTable = NewAnimationTable()
	s.fightScreen.localcoord = [2]int32{320, 240}
	s.ffx["go"] = newFightFx()
	s.ffx["go"].snd = newSnd()
	common := &s.cfg.Common
	common.Const = map[string][]string{"Const": {"data/common.const"}}
	common.Air = map[string][]string{"Air": {"data/common.air"}}
	common.Cmd = map[string][]string{"Cmd": {"data/common.cmd"}}
	common.States = map[string][]string{"States": strings.Fields("data/functions.zss data/action.zss data/demo.zss data/dizzy.zss data/guardbreak.zss data/score.zss data/system.zss data/tag.zss data/training.zss")}
	s.cfg.Options.Life = 100
	s.setGameSize(1280, 720)
	s.fightScreen.round = &FightScreenRound{ctrl_time: 30, over_waittime: 45}
	duelStage(s)
	s.preMatchTime = 0
	s.round = 1
	// Mirror the live round reset. Zero makes P1 win before the first hit.
	s.winTeam = -1
	s.intro = 31
	s.matchTime = 0
	s.maxRoundTime = 14400
	s.curRoundTime = 14400
	s.firstAttack = [3]int{-1, -1, 0}
	s.teamLeader = [2]int{0, 1}
	s.lastCharId = 57
	s.charList = CharList{idMap: make(map[int32]*Char)}
	clear(s.chars[:])
	clear(s.projs[:])
	clear(s.explods[:])
	clear(s.aiInput[:])
}

// Shared illustrated arena geometry from arena_pack.py.
func duelStage(s *System) {
	s.stage = newStage("duel")
	sc := &s.stage.stageCamera
	sc.boundleft = -650
	sc.boundright = 650
	sc.boundhigh = -450
	sc.verticalfollow = .85
	sc.floortension = 200
	sc.tension = 200
	sc.zoomin = 1.06
	sc.zoomout = .8
	sc.zoffset = 635
	sc.localcoord = [2]int32{1280, 720}
	sc.localscl = s.gameWidth / 1280
	s.stage.localscl = sc.localscl
	s.stage.leftbound = -4000
	s.stage.rightbound = 4000
	s.stage.scale = [2]float32{1, 1}
	s.stage.p[0].startx = -432
	s.stage.p[1].startx = 432
	s.stage.p[0].facing = 1
	s.stage.p[1].facing = -1
	s.stage.screenleft = 60
	s.stage.screenright = 60
	s.cam = Camera{stageCamera: *sc}
	s.cam.Init()
	s.xmin = -145
	s.xmax = 145
}

type duelSample struct {
	State, Owner, Time, Anim, Life, Power, Form int32
	X, Y                                        float32
	Ctrl                                        bool
	Move                                        MoveType
	Kind                                        string
}

func recordDuel(c *Char, i int) duelSample {
	return duelSample{c.ss.no, int32(c.ss.sb.playerNo), c.ss.time, c.animNo, c.life, c.power, bop29Memo[i].bop41Form, c.pos[0] * c.localscl, c.pos[1] * c.localscl, c.ctrl(), c.ss.moveType, bop29Kind(c)}
}

func startDuel(t *testing.T, pair [2]*Char) {
	for i, c := range pair {
		pair[1-i].cmd[i].CopyList(c.cmd[i])
		c.selfState(5900, 0, -1, 0, "")
	}
	for i := 0; i < 600; i++ {
		duelFrame(&sys)
		if i >= 2 && !sys.gsf(GSF_intro) {
			break
		}
	}
	for i := 30; i > 0; i-- {
		sys.intro = int32(i)
		if i == 30 {
			for _, c := range pair {
				if !c.asf(ASF_nointroreset) {
					c.posReset()
				}
			}
		}
		duelFrame(&sys)
	}
	sys.intro = 0
	for _, c := range pair {
		c.setCtrl(true)
		if c.ss.no != 0 && !c.asf(ASF_nointroreset) {
			c.selfState(0, -1, -1, 1, "")
		}
	}
	if pair[0].win() || pair[0].lose() {
		t.Fatal("round has a winner before combat")
	}
	if pair[0].inputWait() || pair[1].inputWait() {
		t.Fatal("CPU input blocked")
	}
}

func (d duelSample) changed(v duelSample) bool {
	return d.State != v.State || d.Owner != v.Owner || d.Time < v.Time || d.Life != v.Life ||
		d.Form != v.Form || d.Ctrl != v.Ctrl || d.Move != v.Move
}

func (d duelSample) log(c *Char, i, j int) {
	fmt.Println("AT", i, j, d.State, d.Time, d.Anim, d.Life, d.Power,
		[3]float32{d.X, d.Y, float32(c.ss.stateType)}, d.Ctrl, d.Move, d.Kind,
		len(sys.chars[j]), d.Owner, d.Form, c.moveHit(), c.moveGuarded(), sys.supertime, sys.pausetime)
}

func duelNumber(t *testing.T, name string, fallback int) int {
	v := os.Getenv(name)
	if v == "" {
		return fallback
	}
	n, err := strconv.Atoi(v)
	if err != nil || n < 0 {
		t.Fatal("invalid", name, v)
	}
	return n
}

func TestLiveDuel(t *testing.T) {
	keys := strings.Fields(os.Getenv("DUEL"))
	if len(keys) == 0 {
		t.Skip("set DUEL to two fighter keys")
	}
	if len(keys) != 2 || os.Getenv("BOP_CHAR_ROOT") == "" {
		t.Fatal("expected two installed fighters and BOP_CHAR_ROOT")
	}
	limit := duelNumber(t, "LIMIT", 3600)
	if limit < 1 || limit > 14400 {
		t.Fatal("limit must be between 1 and 14400")
	}
	seed := duelNumber(t, "SEED", 0)
	duelInit()
	Srand(int32(203 + seed))
	bop30Sequence = 23412 + uint64(seed)
	pair := [2]*Char{duelLoad(t, keys[0], 0), duelLoad(t, keys[1], 1)}
	startDuel(t, pair)
	playDuel(t, pair, limit)
}

func playDuel(t *testing.T, pair [2]*Char, limit int) {
	var engaged bool
	var prev [2]duelSample
	var drawings [2]duelDraw
	var sample [2]duelMeasurement
	for i := 0; i < limit; i++ {
		if !sys.gsf(GSF_timerfreeze) {
			sys.curRoundTime--
			sys.curPlayTime++
		}
		duelFrame(&sys)
		for j, c := range pair {
			if i%60 == 0 || i == limit-1 || c.life <= 0 || pair[1-j].life <= 0 {
				p := &bop29Memo[j].plan
				v := &p.duel.stagger
				fmt.Println("DUEL10", i, j, p.exchange.clock, p.duel.intent, v.pursuits, v.repels, v.breaks)
			}
			sample[j].observe(c, pair[1-j], j, int32(i))
			drawings[j].observe(c, i, j)
			d := recordDuel(c, j)
			pos := float64(d.X) + float64(d.Y)
			if math.IsNaN(pos) || math.IsInf(pos, 0) {
				t.Fatal("invalid position", i, j, d)
			}
			engaged = engaged || d.Move == MT_A || d.Life < c.lifeMax
			if i%60 == 0 || i == limit-1 || d.changed(prev[j]) || pair[1-j].life <= 0 {
				d.log(c, i, j)
			}
			prev[j] = d
		}
		if pair[0].life <= 0 || pair[1].life <= 0 {
			break
		}
	}
	if !engaged && limit >= 3600 {
		t.Fatal("neither player engaged")
	}
}
