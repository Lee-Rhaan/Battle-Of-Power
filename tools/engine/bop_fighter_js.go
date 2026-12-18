//go:build js && wasm

package main

import "syscall/js"

// Per-fighter calibration is immutable. Lighting uses the current native
// poses and contact times, and never writes to sprites or their palettes.
type bopProfile struct {
	grade, accent [3]float32
}

// A form or super can hide the native life bars. Retain the last valid
// quality setting independently of HUD visibility until the match ends.
var bopOriginal, bopHD, bopArtActive bool

type bopCel struct {
	uv   [4]float32
	body [5]float32 // visible centre X, top, height, original canvas width and height
}

type bopSheet struct {
	file   string
	frames map[[2]int32]bopCel
}

type bopUpload struct {
	image   js.Value
	texture *Texture_WebGL2
}

var bopUploads = make(map[string]*bopUpload)

func bopReleaseArt() {
	bopArtActive, bopHD = false, false
	clear(bopFlashes[:])
	for _, entry := range bopUploads {
		if entry.texture != nil {
			glDeleteTexture(entry.texture.handle)
		}
	}
	clear(bopUploads)
	clear(bopLineup)
	bopRound = -1
}

// Keep the choice of artwork stable for a full round. A late network
// response cannot swap in a new drawing after the first attack.
var bopLineup = make(map[string]bool)
var bopRound int32 = -1

func bopChooseArt(s *System) {
	if !bopHD || s.round == bopRound {
		return
	}
	// Request complete sets during introductions. Freeze the list at the
	// first active frame, even if the HUD was hidden during the entrance.
	if s.roundState() >= 2 {
		bopRound = s.round
	}
	for _, team := range s.chars {
		if len(team) == 0 || team[0] == nil {
			continue
		}
		key := bop33Key(team[0].gi().def)
		sheets := bopSheets[key]
		ready := len(sheets) != 0
		for _, sheet := range sheets {
			if !bopRequestSheet(sheet.file) {
				ready = false
			}
		}
		// Until active play, all fighters retain their native intro art.
		bopLineup[key] = ready && bopRound == s.round
	}
}

func bopRequestSheet(file string) bool {
	entry := bopUploads[file]
	if entry == nil {
		entry = &bopUpload{image: js.Global().Get("Image").New()}
		entry.image.Set("src", "bop-ui/cels/"+file)
		bopUploads[file] = entry
		return false
	}
	return entry.image.Get("complete").Bool() && entry.image.Get("naturalWidth").Int() > 0
}

func bopSheetTexture(file string) *Texture_WebGL2 {
	entry := bopUploads[file]
	if entry == nil {
		return nil
	}
	if entry.texture != nil {
		return entry.texture
	}
	if !entry.image.Get("complete").Bool() {
		return nil
	}
	w, h := entry.image.Get("naturalWidth").Int(), entry.image.Get("naturalHeight").Int()
	if w < 1 || h < 1 || w > 4096 || h > 4096 {
		return nil
	}
	entry.texture = gfx.newTexture(int32(w), int32(h), 32, true).(*Texture_WebGL2)
	entry.texture.SetDataFromTexImageSource(entry.image)
	return entry.texture
}

func bopHasSheet(c *Char, sprite *SpriteData) bool {
	// A palette change or a different sprite owner may denote a new form.
	// Never substitute a base costume in those states.
	if sprite.bopEffect || sprite.anim == nil || sprite.anim != c.anim || c.spritePN != c.playerNo ||
		c.animPN != c.playerNo || c.gi().remappedpal != [2]int32{1, 1} {
		return false
	}
	key := bop33Key(c.gi().def)
	_, ok := bopSheets[key][c.animNo]
	return ok && bopLineup[key]
}

// Place the new silhouette on the visible native body, after facing has
// been applied but before viewport culling and portrait HUD measurement.
func bopPrepareCel(rp *RenderParams) {
	if !bopHD || rp.customShader.name != "" || rp.bopDraw == nil || rp.bopDraw.bopEffect {
		return
	}
	c := bopSubject(rp)
	if c == nil || !bopHasSheet(c, rp.bopDraw) {
		return
	}
	anim := rp.bopDraw.anim
	if anim.spr == nil || anim.drawidx < 0 || int(anim.drawidx) >= len(anim.frames) {
		return
	}
	frame := anim.frames[anim.drawidx]
	if int32(anim.spr.Group) != frame.Group || int32(anim.spr.Number) != frame.Number {
		return
	}
	sheet := bopSheets[bop33Key(c.gi().def)][c.animNo]
	cel, ok := sheet.frames[[2]int32{frame.Group, frame.Number}]
	if !ok {
		return
	}
	texture := bopSheetTexture(sheet.file)
	if texture == nil {
		return
	}
	body, uv := cel.body, cel.uv
	width, height := float32(rp.size[0]), float32(rp.size[1])
	center, top, visible := body[0], body[1], body[2]
	if width != body[3] || height != body[4] {
		// A later lossless crop has already removed this frame's padding
		// and translated the origin by the same amount.
		center, top, visible = width/2, 0, height
	}
	aspect := (uv[2]*float32(texture.GetWidth()) + 1) / (uv[3]*float32(texture.GetHeight()) + 1)
	span := visible * aspect
	rp.x += rp.xts * (center - span/2)
	rp.y -= rp.ys * top
	rp.xts *= span / width
	rp.xbs *= span / width
	rp.ys *= visible / height
	rp.tex, rp.paltex, rp.mask, rp.bopUV = texture, nil, 0, uv
}

type bopFlash struct {
	end   int32
	guard bool
}

var bopFlashes [MaxSimul * 2]bopFlash

func bopContactLight(pn int, guarded bool) {
	bopFlashes[pn].end = sys.matchTime + 9
	bopFlashes[pn].guard = guarded
}

func bopGlow(c *Char) float32 {
	switch bop29Kind(c) {
	case "super", "form":
		return 1
	case "charge":
		return .68
	case "special":
		return .48
	}
	return 0
}

// Light spills across the gap while either fighter releases energy.
// Keep this read-only: resolving new targets here would affect the AI.
func bopLighting(c *Char, profile bopProfile) ([3]float32, float32) {
	room := bopSky[sys.stage.name]
	if room == [3]float32{} {
		room = [3]float32{.49, .58, .75}
	}
	energy := bopGlow(c)
	for i := range room {
		room[i] = .68*room[i] + (.24+.6*energy)*profile.accent[i]
	}
	flash := bopFlashes[c.playerNo]
	amount := float32(0)
	if left := flash.end - sys.matchTime; left > 0 && left <= 9 {
		amount = float32(left) / 9
		if flash.guard {
			room = [3]float32{.33, .74, 1}
		} else {
			room = [3]float32{1, .69, .34}
		}
	}
	return room, .11*energy + .21*amount
}

func bopSpill(c *Char, room *[3]float32) {
	for _, team := range sys.chars {
		if len(team) == 0 || team[0] == nil {
			continue
		}
		other := team[0]
		if other.teamside < 0 || other.teamside == c.teamside || !other.activelyFighting() {
			continue
		}
		level := bopGlow(other)
		if level <= 0 {
			continue
		}
		gap := Abs(c.interPos[0]*c.localscl - other.interPos[0]*other.localscl)
		gap += Abs(c.interPos[1]*c.localscl - other.interPos[1]*other.localscl)
		weight := max(float32(0), 1-gap/225) * level
		accent := bopFighterArt[bop33Key(other.gi().def)].accent
		for i := range room {
			room[i] += weight * .52 * accent[i]
		}
	}
}

func bopSubject(rp *RenderParams) *Char {
	if !bopArtActive || bopOriginal || rp.bopDraw == nil || sys.stage == nil {
		return nil
	}
	// Exclude scenery and attached full-screen backdrops. World-space
	// costume layers and owned helper bodies still receive reconstruction.
	if rp.bopDraw.bopEffect && (rp.bopDraw.priority < 0 || rp.bopDraw.screen) {
		return nil
	}
	pn := rp.bopDraw.bopOwner - 1
	if pn < 0 || pn >= len(bopFlashes) || len(sys.chars[pn]) == 0 {
		return nil
	}
	return sys.chars[pn][0]
}

func bopBindArt(rp *RenderParams) {
	if rp.customShader.name != "" {
		return
	}
	c := bopSubject(rp)
	if c == nil {
		// Uniforms persist across draws. Disable the fighter branch for
		// backdrops, effects, shadow passes, menus and other sprites.
		gfx.SetUniformF("bopGrade", 0, 0, 0, 0)
		return
	}
	profile := bopFighterArt[bop33Key(c.gi().def)]
	room, flash := bopLighting(c, profile)
	bopSpill(c, &room)
	g := profile.grade
	if uv := rp.bopUV; uv[2] > 0 {
		g = [3]float32{-1, .14, 1.02}
		gfx.SetUniformF("bopCel", uv[0], uv[1], uv[2], uv[3])
	}
	gfx.SetUniformF("bopGrade", g[0], g[1], g[2], c.facing)
	gfx.SetUniformF("bopRadiance", room[0], room[1], room[2], flash)
}
