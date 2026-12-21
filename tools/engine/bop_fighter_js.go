//go:build js && wasm

package main

import (
	"container/list"
	"sort"
	"syscall/js"
)

// Per-fighter calibration is immutable. Lighting uses the current native
// poses and contact times, and never writes to sprites or their palettes.
type bopProfile struct {
	grade, accent [3]float32
}

// Match artwork is independent of the HUD, arena detail and round number.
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
	pixels  js.Value
	size    [2]int32
	texture *Texture_WebGL2
}

var bopUploads = make(map[string]*bopUpload)

// Motion pages contain the same silhouettes, costumes and poses as the
// original archive. Look them up after RemapSprite, including helper bodies.
type bopPose struct {
	page   int
	rect   [4]int32
	source [6]float32 // full width/height, crop left/top, visible width/height
}

type bopAtlas struct {
	pages  []string
	sizes  [][2]int32
	frames string
}

// fighter_art.motion_frames writes 13 big-endian uint16 fields. Search the
// immutable table in place, including for linked sprites and afterimages.
const bopRecordSize = 26

func bopField(row string, column int) uint16 {
	return uint16(row[2*column])<<8 | uint16(row[2*column+1])
}

func (atlas bopAtlas) pose(group, number uint16) (bopPose, bool) {
	count := len(atlas.frames) / bopRecordSize
	i := sort.Search(count, func(i int) bool {
		row := atlas.frames[i*bopRecordSize:]
		g := bopField(row, 0)
		return g > group || g == group && bopField(row, 1) >= number
	})
	if i == count {
		return bopPose{}, false
	}
	row := atlas.frames[i*bopRecordSize:]
	if bopField(row, 0) != group || bopField(row, 1) != number {
		return bopPose{}, false
	}
	pose := bopPose{page: int(bopField(row, 8))}
	for j := range pose.source {
		pose.source[j] = float32(bopField(row, 2+j))
	}
	for j := range pose.rect {
		pose.rect[j] = int32(bopField(row, 9+j))
	}
	return pose, true
}

func bopOriginalPalette(c *Char, draw *SpriteData) bool {
	idx := draw.anim.spr.palidx
	if draw.pfx == nil || idx < 0 || idx >= len(draw.pfx.remap) || draw.pfx.remap[idx] == idx {
		return true
	}
	// SFF1 appends external ACT colors and remaps the base body to its
	// default palette even for player one. Keep alternate costumes indexed.
	gi := c.gi()
	// Android 17's SFF2 body points at the working palette (0,0).
	// His drawings use the published default (1,1) just like the SFF1 packs.
	if gi.palettedata == nil || (gi.sff.header.Version[0] != 1 && bop33Key(gi.def) != "android_17") {
		return false
	}
	base := gi.sff.GetSprite(0, 0)
	slot, ok := gi.palettedata.palList.PalTable[[2]uint16{1, 1}]
	return ok && base != nil && base.palidx == idx && draw.pfx.remap[idx] == slot
}

func bopMotionPose(c *Char, draw *SpriteData) (string, bopPose) {
	anim := draw.anim
	if anim == nil || anim.spr == nil || anim.sff != c.gi().sff {
		return "", bopPose{}
	}
	key := bop33Key(c.gi().def)
	if !bopLineup[key] {
		return "", bopPose{}
	}
	spr := anim.spr
	atlas := bopMotion[key]
	pose, ok := atlas.pose(spr.Group, spr.Number)
	if !ok {
		return "", bopPose{}
	}
	// An alternate color map may itself be a transformation. Preserve the
	// indexed shader in that case instead of baking in the default palette.
	if !bopOriginalPalette(c, draw) {
		return "", bopPose{}
	}
	return atlas.pages[pose.page], pose
}

// A generated drawing can be wider or narrower than its pixel-art template.
// Fit the body by height and centre, not by stretching both axes independently.
// Keep the native reach for elongated weapons, effects and helper sprites.
func bopFitBody(rp *RenderParams, pose bopPose) {
	width := pose.source[4]
	height := pose.source[5]
	if width >= height*1.65 || height < 16 {
		return
	}
	aspect := float32(pose.rect[2]) / float32(pose.rect[3])
	ratio := max(float32(.85), min(float32(1.35), height*aspect/width))
	rp.x += rp.xts * float32(rp.size[0]) * (1 - ratio) / 2
	rp.xts *= ratio
	rp.xbs *= ratio
}

func bopApplyMotion(rp *RenderParams, file string, pose bopPose, root bool) {
	body := pose.source
	w, h := float32(rp.size[0]), float32(rp.size[1])
	original := w == body[0] && h == body[1]
	// The lossless SFF crop can move the origin before the draw call.
	if !original && (w != body[4] || h != body[5]) {
		return
	}
	texture := bopPoseTexture(bopUploads[file], pose.rect)
	if texture == nil {
		return
	}
	if original {
		rp.x += rp.xts * body[2]
		rp.y -= rp.ys * body[3]
		rp.xts *= body[4] / w
		rp.xbs *= body[4] / w
		rp.ys *= body[5] / h
	}
	if root {
		bopFitBody(rp, pose)
	}
	// Sample between texel centers exactly as on the packed page.
	dx, dy := 1/float32(pose.rect[2]), 1/float32(pose.rect[3])
	rp.tex, rp.paltex, rp.mask = texture, nil, 0
	rp.bopUV = [4]float32{dx / 2, dy / 2, 1 - dx, 1 - dy}
}

// Motion sheets are delivery containers, not draw textures. Keep a bounded
// working set of actual poses, shared by aliases, mirrors and afterimages.
type bopPoseKey struct {
	page *bopUpload
	rect [4]int32
}

type bopCachedPose struct {
	key     bopPoseKey
	texture *Texture_WebGL2
}

const bopPoseBudget = 24 << 20

var bopPoses = make(map[bopPoseKey]*list.Element)
var bopPoseOrder list.List
var bopPoseBytes int32

func bopEvictPose() {
	old := bopPoseOrder.Remove(bopPoseOrder.Back()).(bopCachedPose)
	delete(bopPoses, old.key)
	bopPoseBytes -= old.key.rect[2] * old.key.rect[3] * 4
	glDeleteTexture(old.texture.handle)
}

func bopPoseTexture(page *bopUpload, rect [4]int32) *Texture_WebGL2 {
	if page == nil {
		return nil
	}
	key := bopPoseKey{page, rect}
	if entry := bopPoses[key]; entry != nil {
		bopPoseOrder.MoveToFront(entry)
		return entry.Value.(bopCachedPose).texture
	}
	x, y, w, h := rect[0], rect[1], rect[2], rect[3]
	if x < 0 || y < 0 || w < 1 || h < 1 || x+w > page.size[0] || y+h > page.size[1] {
		return nil
	}
	bytes := w * h * 4
	for bopPoseBytes+bytes > bopPoseBudget && bopPoseOrder.Len() > 0 {
		bopEvictPose()
	}
	texture := gfx.newTexture(w, h, 32, true).(*Texture_WebGL2)
	texture.SetDataFromTexImageSource(page.pixels.Invoke(x, y, w, h))
	bopPoses[key] = bopPoseOrder.PushFront(bopCachedPose{key, texture})
	bopPoseBytes += bytes
	return texture
}

// Keep only three adjacent pages in GPU memory. A whole moveset at full
// resolution can be much larger than the mobile WebGL texture budget.
var bopRecent []*bopUpload

func bopTouchPage(page *bopUpload) {
	for i, item := range bopRecent {
		if item == page {
			copy(bopRecent[i:], bopRecent[i+1:])
			bopRecent[len(bopRecent)-1] = page
			return
		}
	}
	if len(bopRecent) == 3 {
		old := bopRecent[0]
		glDeleteTexture(old.texture.handle)
		old.texture = nil
		bopRecent = bopRecent[1:]
	}
	bopRecent = append(bopRecent, page)
}

func bopReleaseArt() {
	for bopPoseOrder.Len() > 0 {
		bopEvictPose()
	}
	bopRecent = nil
	bopArtActive, bopHD, bopOriginal = false, false, false
	clear(bopFlashes[:])
	for _, entry := range bopUploads {
		if entry.texture != nil {
			glDeleteTexture(entry.texture.handle)
		}
	}
	clear(bopUploads)
	clear(bopLineup)
}

// Resolve the actual combatants before the first intro frame, even in modes
// that skip the picker. Late pages cannot change a fighter between rounds.
var bopLineup = make(map[string]bool)

func bopPrepareMatchArt(s *System) {
	live := js.Global().Get("BOPLive")
	if !live.Truthy() || live.Get("prepareMotion").Type() != js.TypeFunction {
		return
	}
	bopOriginal = !live.Get("enhanced").Truthy()
	bopArtActive = true
	if bopOriginal {
		return
	}
	files := make([]any, 0)
	for _, team := range s.chars {
		if len(team) == 0 || team[0] == nil {
			continue
		}
		key := bop33Key(team[0].gi().def)
		if _, seen := bopLineup[key]; seen {
			continue
		}
		bopLineup[key] = false
		for _, file := range bopMotion[key].pages {
			files = append(files, file)
		}
		for _, sheet := range bopSheets[key] {
			files = append(files, sheet.file)
		}
	}
	if len(bopLineup) == 0 {
		return
	}
	// prepareMotion always settles within the browser's preload deadline.
	// Yield the WASM goroutine so fetch and worker callbacks can run.
	done := make(chan struct{})
	finish := js.FuncOf(func(js.Value, []js.Value) any {
		close(done)
		return nil
	})
	defer finish.Release()
	live.Call("prepareMotion", files).Call("then", finish, finish)
	<-done
	for key := range bopLineup {
		bopLineup[key] = bopReadyArt(key)
		bopHD = bopHD || bopLineup[key]
	}
}

// Publish only complete sets. A missing or stale page must not keep the
// other decoded pages of that fighter alive until the end of the match.
func bopReadyArt(key string) bool {
	atlas, sheets := bopMotion[key], bopSheets[key]
	set := make(map[string]*bopUpload, len(atlas.pages)+len(sheets))
	for i, file := range atlas.pages {
		set[file] = bopReadPage(file, atlas.sizes[i])
	}
	for _, sheet := range sheets {
		set[sheet.file] = bopReadPage(sheet.file, [2]int32{})
	}
	for _, page := range set {
		if page == nil {
			return false
		}
	}
	for file, page := range set {
		bopUploads[file] = page
	}
	return len(set) > 0
}

// Keep the crop function and page bounds in Go. A new pose needs only one
// call into the browser before its texture upload, and cached poses need none.
func bopReadPage(file string, expected [2]int32) *bopUpload {
	image := js.Global().Call("BOPMotionImage", file)
	if !image.Truthy() || !image.Get("complete").Bool() {
		return nil
	}
	size := [2]int32{int32(image.Get("naturalWidth").Int()), int32(image.Get("naturalHeight").Int())}
	if expected != [2]int32{} && size != expected {
		return nil
	}
	pixels := image.Get("pixels")
	if pixels.Type() != js.TypeFunction || size[0] <= 0 || size[1] <= 0 {
		return nil
	}
	return &bopUpload{pixels: pixels, size: size}
}

func bopSheetTexture(file string) *Texture_WebGL2 {
	entry := bopUploads[file]
	if entry == nil {
		return nil
	}
	if entry.texture != nil {
		bopTouchPage(entry)
		return entry.texture
	}
	w, h := entry.size[0], entry.size[1]
	if w > 4096 || h > 4096 {
		return nil
	}
	entry.texture = gfx.newTexture(w, h, 32, true).(*Texture_WebGL2)
	entry.texture.SetDataFromTexImageSource(entry.pixels.Invoke(0, 0, w, h))
	bopTouchPage(entry)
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
// The original translucent guardian sprites combine AIR addition with a
// full-form Trans controller. Keep addition on the aura and weapon effects,
// but composite the illustrated armour once using its own alpha channel.
func bopGuardianBody(key string, group uint16) bool {
	switch key {
	case "kakashi", "sasuke", "sasuke_rinnegan_vegetto":
		return group == 3000
	case "itachi", "sasuke_the_last_vegetto":
		return group == 4090
	case "madara_all_forms":
		return group == 3000 || group == 30000 || group == 1077 || group == 10770
	}
	return false
}

func bopGuardianBlend(rp *RenderParams, key string, group uint16) {
	if rp.bopUV[2] > 0 && rp.blendMode == TT_add && rp.blendAlpha[1] == 255 && bopGuardianBody(key, group) {
		rp.blendMode = TT_none
		rp.blendAlpha[1] = 0
	}
}

func bopPrepareCel(rp *RenderParams) {
	if !bopHD || rp.customShader.name != "" {
		return
	}
	c := bopSubject(rp)
	if c == nil {
		return
	}
	if file, pose := bopMotionPose(c, rp.bopDraw); file != "" {
		root := rp.bopDraw.anim == c.anim || rp.bopDraw.anim == c.animBackup
		bopApplyMotion(rp, file, pose, root)
		if root && !rp.bopDraw.bopEffect && rp.blendMode == TT_add {
			bopGuardianBlend(rp, bop30Key(c), rp.bopDraw.anim.spr.Group)
		}
		return
	}
	if !bopHasSheet(c, rp.bopDraw) {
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

// Negative grades select illustrated poses. TankMan also carries the phase of
// the reflection in this channel, without a second pass or texture upload.
func bopIllustrationGrade(key string, c *Char, draw *SpriteData) float32 {
	if key != "luffy" || c.ss.no < 13601 || c.ss.no > 13608 || c.ss.sb.playerNo != c.playerNo {
		return -1
	}
	s := draw.anim.spr
	if s.Group != 0 || s.Number < 1842 || s.Number > 1846 {
		return -1
	}
	// Let the light travel slowly at rest and follow the windup in combat.
	period := int32(108)
	if c.ss.no == 13604 {
		period = 26
	} else if c.ss.no != 13601 {
		period = 18
	}
	return -2 - float32(c.ss.time%period)/float32(period)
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
	key := bop33Key(c.gi().def)
	profile := bopFighterArt[key]
	room, flash := bopLighting(c, profile)
	bopSpill(c, &room)
	g := profile.grade
	if uv := rp.bopUV; uv[2] > 0 {
		g = [3]float32{bopIllustrationGrade(key, c, rp.bopDraw), .14, 1.02}
		gfx.SetUniformF("bopCel", uv[0], uv[1], uv[2], uv[3])
	}
	gfx.SetUniformF("bopGrade", g[0], g[1], g[2], c.facing)
	gfx.SetUniformF("bopRadiance", room[0], room[1], room[2], flash)
}
