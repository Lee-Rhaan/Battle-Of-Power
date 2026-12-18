package main

var bopRenderCulls int

// The engine advances input, AI and physics on every tick. At the native
// 60 Hz rate, use the existing skip path for presentation only. Count real
// missed deadlines separately from deliberately omitted frames.
type bopPacer struct {
	automatic, half, shown                      bool
	ticks, late, stable, omitted, total, missed int
}

func (p *bopPacer) skip(late bool) bool {
	p.total++
	if late {
		p.missed++
	}
	if p.automatic {
		p.ticks++
		if late {
			p.late++
		}
		if p.ticks == 120 {
			if p.late >= 18 {
				p.half = true
			}
			if p.half && p.late <= 2 {
				p.stable++
				if p.stable == 4 {
					p.half = false
					p.stable = 0
				}
			} else {
				p.stable = 0
			}
			p.ticks, p.late = 0, 0
		}
	}
	if late {
		p.shown = false
		return true
	}
	if p.half && p.shown {
		p.shown = false
		p.omitted++
		return true
	}
	p.shown = true
	return false
}

// Calculate each world-space rectangle once for multi-box, unrotated
// pairs. The native single-box and rotated cases use the upstream path.
func bopWorldBox(b [4]float32, scale, pos [2]float32, facing float32) [4]float32 {
	if facing < 0 {
		b[0], b[2] = -b[2], -b[0]
	}
	return [4]float32{b[0]*scale[0] + pos[0], b[1]*scale[1] + pos[1], b[2]*scale[0] + pos[0], b[3]*scale[1] + pos[1]}
}

func bopOverlap(a [][4]float32, as, ap [2]float32, af float32, b [][4]float32, bs, bp [2]float32, bf float32) bool {
	var transformed [32][4]float32
	bounds := bopWorldBox(b[0], bs, bp, bf)
	transformed[0] = bounds
	for j := 1; j < len(b); j++ {
		y := bopWorldBox(b[j], bs, bp, bf)
		transformed[j] = y
		bounds[0] = min(bounds[0], y[0])
		bounds[1] = min(bounds[1], y[1])
		bounds[2] = max(bounds[2], y[2])
		bounds[3] = max(bounds[3], y[3])
	}
	for _, box := range a {
		x := bopWorldBox(box, as, ap, af)
		if x[0] > bounds[2] || x[2] < bounds[0] || x[1] > bounds[3] || x[3] < bounds[1] {
			continue
		}
		for _, y := range transformed[:len(b)] {
			if x[0] <= y[2] && y[0] <= x[2] && x[1] <= y[3] && y[1] <= x[3] {
				return true
			}
		}
	}
	return false
}

// Extra drawing space on each side of the original 16:9 frame. The game
// camera, collision system and character scripts keep their usual coordinates.
var bopPadding int32

func bopPortraitClipRect(rect, screen [4]int32) [4]int32 {
	if bopPadding > 0 && rect == screen {
		rect[1] -= bopPadding
		rect[3] += 2 * bopPadding
	}
	return rect
}

// The engine supplies top-down rectangles. GL scissors start at the bottom.
func bopScissorY(screenH, y, height int32) int32 {
	return screenH + bopPadding - (y + height)
}

// Called after initRenderSpriteQuad. Keep an extra pixel for rasterization.
func bopOutside(x, y, w, h, cy, vertical, screenW, screenH float32) bool {
	y1 := cy + (y-h-cy)*vertical
	y2 := cy + (y-cy)*vertical
	return max(x, x+w) < -1 || min(x, x+w) > screenW+1 || max(y1, y2) < -screenH-float32(bopPadding)-1 || min(y1, y2) > float32(bopPadding)+1
}

// Join consecutive horizontal tiles with degenerate triangles. Preserve
// winding, UV bias and draw order, including negative horizontal scale.
func bopTileStrip(out []float32, left, right int32, step, x1, x2, y1, y2 float32) []float32 {
	const bias float32 = 0.000002
	for i := left; i < right; i++ {
		a, b := x1+float32(i)*step, x2+float32(i)*step
		if len(out) > 0 {
			out = append(out, out[len(out)-4:]...)
			out = append(out, b, y1, 1, 1-bias)
		}
		out = append(out, b, y1, 1, 1-bias, b, y2, 1, 0, a, y1, bias, 1-bias, a, y2, bias, 0)
	}
	return out
}
