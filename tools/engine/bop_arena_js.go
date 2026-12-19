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

// One cached WebGL upload per decoded portrait, shared by every frame.
// Never draw over layer 0 unless a complete matching texture is available.
var portraitSource js.Value
var portraitTexture *Texture_WebGL2

var portraitView js.Value
var portraitTarget *Texture_WebGL2
var portraitFBO uint32
var portraitWidth, portraitHeight int32

func closePortraitTarget() {
	bopPadding = 0
	if portraitTarget == nil {
		return
	}
	glDeleteFramebuffer(portraitFBO)
	glDeleteTexture(portraitTarget.handle)
	portraitTarget = nil
	canvas := sys.window.canvas
	canvas.Set("width", portraitWidth)
	canvas.Set("height", portraitHeight)
	canvas.Get("classList").Call("remove", "portrait-battle")
}

// A single colour attachment is enough for the 2D stages. Allocate once per
// match/orientation and keep the normal framebuffer for menus and landscape.
func openPortraitTarget(width, height int32) bool {
	closePortraitTarget()
	portraitTarget = gfx.newTexture(width, height, 32, false).(*Texture_WebGL2)
	portraitTarget.SetData(nil)
	glBindTexture(gl_TEXTURE_2D, 0)
	portraitFBO = glGenFramebuffer()
	glBindFramebuffer(gl_FRAMEBUFFER, portraitFBO)
	glFramebufferTexture2D(gl_FRAMEBUFFER, gl_COLOR_ATTACHMENT0, gl_TEXTURE_2D, portraitTarget.handle, 0)
	canvas := sys.window.canvas
	portraitWidth, portraitHeight = int32(canvas.Get("width").Int()), int32(canvas.Get("height").Int())
	if glCheckFramebufferStatus(gl_FRAMEBUFFER) != gl_FRAMEBUFFER_COMPLETE {
		closePortraitTarget()
		glBindFramebuffer(gl_FRAMEBUFFER, gfx.(*Renderer_WebGL2).fbo)
		return false
	}
	canvas.Set("width", width)
	canvas.Set("height", height)
	canvas.Get("classList").Call("add", "portrait-battle")
	return true
}

func beginPortraitTarget(s *System, ratio float64) {
	w, h := s.scrrect[2], s.scrrect[3]
	if ratio < 1 || ratio > 3 || s.msaa > 0 || len(gfx.(*Renderer_WebGL2).postShaderSelect) != 1 {
		closePortraitTarget()
		return
	}
	// Round up to avoid reallocations when mobile browser chrome moves.
	step := w / 8
	height := min(4096, (int32(float64(w)*ratio)+step-1)/step*step)
	if portraitTarget == nil || portraitTarget.height != height {
		if !openPortraitTarget(w, height) {
			return
		}
	}
	bopPadding = (height - h) / 2
	glBindFramebuffer(gl_FRAMEBUFFER, portraitFBO)
	glViewport(0, 0, w, height)
}

func (r *Renderer_WebGL2) presentPortrait() {
	r.DisableScissor()
	glBindFramebuffer(gl_READ_FRAMEBUFFER, portraitFBO)
	glBindFramebuffer(gl_DRAW_FRAMEBUFFER, 0)
	w, h := portraitTarget.width, portraitTarget.height
	glBlitFramebuffer(0, 0, w, h, 0, 0, w, h, gl_COLOR_BUFFER_BIT, gl_NEAREST)
	glBindFramebuffer(gl_FRAMEBUFFER, 0)
	bopPadding = 0
}

func releasePortrait() {
	bopTallSprite = false
	closePortraitTarget()
	portraitView = js.Undefined()
	if portraitTexture != nil {
		glDeleteTexture(portraitTexture.handle)
		portraitTexture = nil
		portraitSource = js.Undefined()
	}
}

func preparePortrait(s *System, x, y, scale float32) {
	bopTallSprite = false
	defer func() {
		if recover() != nil {
			releasePortrait()
			glBindFramebuffer(gl_FRAMEBUFFER, gfx.(*Renderer_WebGL2).fbo)
		}
	}()
	callback := js.Global().Get("BOPPortraitFrame")
	if callback.Type() != js.TypeFunction || s.stage == nil {
		releasePortrait()
		return
	}
	shake := s.envShake.getOffset()
	sx, sy := 1280/float32(s.gameWidth), 720/float32(s.gameHeight)
	pan := (s.cam.Offset[0] - x*scale*s.cam.BaseScale()) * sx
	ground := (s.cam.GroundLevel() + s.cam.Offset[1] - y - shake[1]) * sy
	view := callback.Invoke(s.stage.name, pan, ground, scale, shake[0]*sx, s.brightness)
	if !view.Truthy() {
		releasePortrait()
		return
	}
	image := view.Index(0)
	if portraitTexture == nil || !portraitSource.Equal(image) {
		releasePortrait()
		w, h := image.Get("naturalWidth").Int(), image.Get("naturalHeight").Int()
		if w <= 0 || h <= 0 || w > 4096 || h > 4096 {
			return
		}
		portraitTexture = gfx.newTexture(int32(w), int32(h), 32, true).(*Texture_WebGL2)
		portraitTexture.SetDataFromTexImageSource(image)
		portraitSource = image
	}
	portraitView = view
	beginPortraitTarget(s, view.Index(5).Float())
}

func bopDrawPortrait(s *System) bool {
	if portraitTexture == nil {
		return false
	}
	view := portraitView
	tex := portraitTexture
	dx, dy := float32(s.scrrect[2])/1280, float32(s.scrrect[3])/720
	left, top := float32(view.Index(1).Float())*dx, float32(view.Index(2).Float())*dy
	xs := float32(view.Index(3).Float()) * dx / float32(tex.width)
	ys := float32(view.Index(4).Float()) * dy / float32(tex.height)
	RenderSprite(RenderParams{
		tex: tex, size: [2]uint16{uint16(tex.width), uint16(tex.height)},
		x: -left, y: -top, xts: xs, xbs: xs, ys: ys, vs: 1, xas: 1, yas: 1,
		window: &s.scrrect, mask: -1, pfx: s.bgPalFX,
		blendMode: TT_none, blendAlpha: [2]int32{int32(255 * s.brightness), 0},
	})
	return true
}

func bopArenaContact(c *Char, guard bool) {
	pn := c.playerNo
	if pn < 0 || pn >= len(arenaHits) || len(sys.chars[pn]) == 0 || sys.chars[pn][0] != c {
		return
	}
	bopContactLight(pn, guard)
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
	result := cb.Invoke(arenaBuffer, names, s.stage.name, center, ground, unit, arenaResult(s), bopTallSprite)
	if result.Type() != js.TypeNumber {
		return false
	}
	bopOriginal = result.Int()&8 != 0
	bopHD = !bopOriginal && len(bopSheets)+len(bopMotion) != 0
	bopArtActive = true
	bopChooseArt(s)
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
	if sys.frameSkip {
		return
	}
	sprite.bopOwner = c.playerNo + 1
	if c.helperIndex != 0 || !bopArenaActive || bopOriginal || arenaDetail < 1 ||
		(bopHD && bopHasSheet(c, sprite)) ||
		c.aimg != nil || sprite.trans != TT_default || sprite.customShader.name != "" ||
		sprite.anim == nil || sprite.anim.curtrans != TT_none || sprite.pfx == nil || sprite.pfx.enable {
		return
	}
	if file, _ := bopMotionPose(c, sprite); file != "" {
		return
	}
	rim := *sprite
	rim.bopOwner = 0
	palette := PalFX{enable: true, eMul: [3]int32{256, 256, 256}, remap: sprite.pfx.remap}
	for i, channel := range bopFighterArt[bop33Key(c.gi().def)].accent {
		palette.eAdd[i] = int32(channel * 240)
	}
	rim.pfx = &palette
	rim.priority--
	rim.trans = TT_add
	rim.alpha = [2]int32{38, 255}
	rim.pos[0] -= c.facing * .7
	rim.pos[1] -= .7
	sys.spriteList.add(&rim)
	// Short, fading exposure along the real velocity vector. Ignore teleports
	// and freeze the trail during hit stop. Never draw it below the floor.
	vx, vy := c.vel[0]*c.localscl*c.facing, c.vel[1]*c.localscl
	speed := max(Abs(vx), Abs(vy))
	if arenaDetail != 2 || speed <= 5 || speed >= 25 || c.hitPause() {
		return
	}
	for i, opacity := range [2]int32{44, 19} {
		trail := rim
		lag := float32(i+1) * 1.2
		trail.pos[0] -= vx * lag
		trail.pos[1] = min(rim.pos[1]-vy*lag, max(rim.pos[1], float32(0)))
		trail.alpha = [2]int32{opacity, 255}
		sys.spriteList.add(&trail)
	}
}
