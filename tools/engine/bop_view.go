package main

// Report sprites that would overlap the portrait HUD on the next frame.
// Measure drawn art, including helpers, independently of collision boxes.
var bopTallSprite bool

func bopFrameSprite(rp *RenderParams) {
	if bopPadding == 0 || rp.bopDraw == nil {
		return
	}
	if s := rp.bopDraw; s.bopEffect && (s.screen || s.priority < 0) {
		bopCoverBackdrop(rp)
		return
	}
	height := float32(sys.scrrect[3])
	dy := rp.ys * float32(rp.size[1])
	dx := rp.xts * float32(rp.size[0])
	if Abs(dy) > .75*height && max(rp.y, rp.y-dy) > .2*height &&
		min(rp.y, rp.y-dy) < 0 && max(rp.x, rp.x+dx) > 0 && min(rp.x, rp.x+dx) < float32(sys.scrrect[2]) {
		bopTallSprite = true
	}
}

// Only full-frame Explod backdrops get a centre crop. Weapons, projectiles,
// characters and giant helpers keep their authored size and world anchor.
func bopCoverBackdrop(rp *RenderParams) {
	if !rp.rot.IsZero() || rp.projectionMode != 0 ||
		rp.tile.xflag != 0 || rp.tile.yflag != 0 || rp.rxadd != 0 || rp.window != &sys.scrrect {
		return
	}
	w, h := float32(sys.scrrect[2]), float32(sys.scrrect[3])
	dx, dy := rp.xts*float32(rp.size[0]), rp.ys*float32(rp.size[1])
	if min(rp.x, rp.x+dx) > .03*w || max(rp.x, rp.x+dx) < .97*w ||
		min(rp.y, rp.y-dy) > -.97*h || max(rp.y, rp.y-dy) < -.03*h {
		return
	}
	scale := (h + 2*float32(bopPadding)) / Abs(dy)
	if scale <= 1 {
		return
	}
	rp.x = (w - dx*scale) / 2
	rp.y = (dy*scale - h) / 2
	rp.xts *= scale
	rp.xbs *= scale
	rp.ys *= scale
}
