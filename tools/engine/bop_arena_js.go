//go:build js && wasm

package main

import (
	"encoding/binary"
	"path"
	"strings"
	"syscall/js"
)

// Read-only snapshot at the final camera transform. Keep one typed array across
// frames so the browser doesn't allocate JS objects per player per draw.
var bopArenaActive bool
var arenaDetail int
var arenaRecord bool
var arenaHits [MaxSimul * 2]int32
var arenaBuffer js.Value
var arenaBytes [4 * (8 + MaxSimul*2*13)]byte

func bopArenaContact(c *Char, guard bool) {
	pn := c.playerNo
	if pn < 0 || pn >= len(arenaHits) || len(sys.chars[pn]) == 0 || sys.chars[pn][0] != c {
		return
	}
	arenaHits[pn] = (arenaHits[pn] + 2) &^ 1
	if guard {
		arenaHits[pn]++
	}
}

func bopArenaFrame(s *System, x, y, scale float32) (active bool) {
	// Never suppress native bars on a missing or failed presentation layer.
	defer func() {
		if recover() != nil {
			active = false
		}
	}()
	cb := js.Global().Get("BOPArenaFrame")
	if cb.Type() != js.TypeFunction {
		return false
	}
	fs := &s.fightScreen
	off := func() bool {
		if bopArenaActive {
			cb.Invoke()
		}
		return false
	}
	if !fs.visible() || !fs.bars || s.stage == nil || s.gsf(GSF_nobardisplay) || s.gsf(GSF_notimedisplay) {
		return off()
	}
	if !arenaBuffer.Truthy() {
		arenaBuffer = js.Global().Get("Uint8Array").New(len(arenaBytes))
	}
	names, size := arenaSnapshot(s, x, y, scale)
	if size == 0 {
		return off()
	}
	js.CopyBytesToJS(arenaBuffer, arenaBytes[:size])
	// Camera coordinates for world-anchored scenery and the engine's actual round result.
	cs := scale * s.cam.BaseScale()
	center := (s.cam.Offset[0]-x*cs)*1280/float32(s.gameWidth) + 640
	ground := (s.cam.GroundLevel() + s.cam.Offset[1] - y) * 720 / float32(s.gameHeight)
	unit := cs * 1280 / float32(s.gameWidth)
	result := cb.Invoke(arenaBuffer, names, s.stage.name, center, ground, unit, arenaResult(s))
	if result.Type() != js.TypeNumber {
		return false
	}
	arenaRecord = result.Int()&4 != 0
	arenaDetail = (result.Int() & 3) - 1
	return arenaDetail >= 0
}

// Bits 0–1: winning side (1 or 2). Flags are set only after native adjudication.
func arenaResult(s *System) int {
	if s.winTeam < 0 || s.roundState() < 3 {
		return 0
	}
	result := s.winTeam + 1
	if s.finishType == FT_KO {
		result |= 4
	}
	if t := s.winType[s.winTeam]; t >= WT_PNormal && t < WT_CNormal {
		result |= 8
	}
	if s.decisiveRound[s.winTeam] {
		result |= 16
	}
	return result
}

// Sample only requested frames, after the WebGL blit and before SwapBuffers.
// A capture failure must never interrupt native presentation.
func bopArenaPresented() {
	if !bopArenaActive || !arenaRecord {
		return
	}
	arenaRecord = false
	defer func() { _ = recover() }()
	if record := js.Global().Get("BOPRecordFrame"); record.Type() == js.TypeFunction {
		record.Invoke()
	}
}

// Keep the native display if a character hides part of its HUD.
func arenaFighter(s *System, pn int) *Char {
	if pn < 0 || pn >= len(arenaHits) || len(s.chars[pn]) == 0 {
		return nil
	}
	c := s.chars[pn][0]
	if c == nil || c.asf(ASF_nolifebardisplay) || c.asf(ASF_nopowerbardisplay) ||
		c.asf(ASF_nofacedisplay) || c.asf(ASF_nonamedisplay) ||
		c.asf(ASF_nowinicondisplay) || c.asf(ASF_nocombodisplay) {
		return nil
	}
	return c
}

// Write the eight-word header and thirteen words per fighter consumed by live.js.
// A zero byte count means an incomplete team, so no partial frame is published.
func arenaSnapshot(s *System, x, y, scale float32) (string, int) {
	at := 0
	put := func(values ...int32) {
		for _, v := range values {
			binary.LittleEndian.PutUint32(arenaBytes[at:], uint32(v))
			at += 4
		}
	}
	seconds := int32(-1)
	if f := s.curFramesPerCount; f > 0 && s.curRoundTime >= 0 {
		seconds = (s.curRoundTime + f - 1) / f
	}
	put(s.round, s.roundState(), seconds, s.wins[0], s.wins[1], s.matchWins[0], s.matchWins[1], 0)
	cs := scale * s.cam.BaseScale()
	var names strings.Builder
	for side, order := range s.fightScreen.teamOrder {
		if len(order) == 0 {
			return "", 0
		}
		for _, pn := range order {
			c := arenaFighter(s, pn)
			if c == nil {
				return "", 0
			}
			px := .5 + (s.cam.Offset[0]+(c.interPos[0]*c.localscl-x)*cs)/float32(s.gameWidth)
			py := (s.cam.GroundLevel() + s.cam.Offset[1] - y + c.interPos[1]*c.localscl*cs) / float32(s.gameHeight)
			height := c.baseHeightTop() * c.localscl * cs / float32(s.gameHeight)
			put(int32(side), int32(pn), c.life, c.lifeMax, c.getPower(), c.powerOwner().powerMax, c.comboCount(), int32(px*10000), int32(py*10000), int32(height*10000), arenaHits[pn], int32(c.pos[1]*c.localscl), int32(c.facing))
			gi := c.gi()
			names.WriteString(strings.TrimSuffix(strings.ToLower(path.Base(strings.ReplaceAll(gi.def, "\\", "/"))), ".def") + "\t" + gi.displayname + "\n")
		}
	}
	binary.LittleEndian.PutUint32(arenaBytes[28:], uint32((at/4-8)/13))
	return names.String(), at
}

// An independent draw record keeps palette, animation, collision and native
// afterimages intact. Never duplicate helpers, fades or custom shaders.
func bopArenaRim(c *Char, sprite *SpriteData) {
	if !bopArenaActive || arenaDetail < 1 || sys.frameSkip || c.helperIndex != 0 ||
		c.aimg != nil || sprite.trans != TT_default || sprite.customShader.name != "" ||
		sprite.anim == nil || sprite.anim.curtrans != TT_none || sprite.pfx == nil || sprite.pfx.enable {
		return
	}
	rim := *sprite
	palette := PalFX{enable: true, eMul: [3]int32{256, 256, 256}, remap: sprite.pfx.remap}
	palette.eAdd = [3]int32{85, 182, 245}
	if c.teamside == 1 {
		palette.eAdd = [3]int32{255, 170, 80}
	}
	rim.pfx = &palette
	rim.priority--
	rim.trans = TT_add
	rim.alpha = [2]int32{95, 255}
	rim.pos[0] -= c.facing * .7
	rim.pos[1] -= .7
	sys.spriteList.add(&rim)
	// One translucent silhouette trailing real high-speed travel in cinematic mode.
	speed := c.vel[0] * c.localscl
	if arenaDetail == 2 && Abs(speed) > 5 && Abs(speed) < 25 && !c.hitPause() {
		trail := rim
		trail.pos[0] -= speed * c.facing * 1.7
		trail.alpha = [2]int32{49, 255}
		sys.spriteList.add(&trail)
	}
}
