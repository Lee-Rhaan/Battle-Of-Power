package main

import (
	"bytes"
	"testing"
)

func TestPageResidency(t *testing.T) {
	const size = 512 * 256
	pixels := bytes.Repeat([]byte{1, 7, 0, 90}, size/4)
	raw := compressed(pixels)
	cache := bopPageCache{limit: 4 * size}
	var frames []*Texture_WebGL2
	for i := 0; i < 32; i++ {
		s := &Sprite{Size: [2]uint16{512, 256}, coldepth: 8}
		if err := bopReadIndexed(s, bytes.NewReader(raw), uint32(len(raw)+4)); err != nil {
			t.Fatal(err)
		}
		drain()
		tex := s.Tex.(*Texture_WebGL2)
		if tex.handle != 0 || tex.page == nil {
			t.Fatal("allocated a texture before draw")
		}
		frames = append(frames, tex)
	}
	before := deletes
	for _, tex := range frames {
		if !bytes.Equal(cache.resident(tex), pixels) || tex.handle == 0 {
			t.Fatal("missing pixels")
		}
		if cache.resident(tex) != nil || cache.bytes > cache.limit {
			t.Fatal("duplicate upload or over budget")
		}
	}
	first := frames[0]
	serial := first.serial
	if first.handle != 0 || deletes-before != 28 {
		t.Fatal("old pages still resident")
	}
	if !bytes.Equal(cache.resident(first), pixels) || first.serial == serial {
		t.Fatal("failed to restore evicted frame with a fresh binding")
	}
}

func TestPagePCX(t *testing.T) {
	buf := make([]byte, 6)
	if err := bopDecodePCX(buf, []byte{1, 2, 3, 0, 0xc2, 4, 5}, 3, 4); err != nil || !bytes.Equal(buf, []byte{1, 2, 3, 4, 4, 5}) {
		t.Fatal("PCX padding", err, buf)
	}
	if err := bopDecodePCX(buf, []byte{7, 0}, 3, 4); err != nil || !bytes.Equal(buf, []byte{7, 0, 0, 0, 0, 0}) {
		t.Fatal("PCX transparent tail", err, buf)
	}
	for _, bad := range [][]byte{{0xc0, 1}, {0xc1}, {1, 2}} {
		if bopDecodePCX(buf, bad, 3, 4) == nil {
			t.Fatal("bad PCX accepted")
		}
	}
	s := &Sprite{Size: [2]uint16{512, 256}}
	raw := bytes.Repeat([]byte{0xe0, 7}, 512*256/32)
	if !bopPageSprite(s, raw, 512*256, 512) {
		t.Fatal("PCX not paged")
	}
	drain()
	cache := bopPageCache{limit: 64 << 20}
	if !bytes.Equal(cache.resident(s.Tex.(*Texture_WebGL2)), bytes.Repeat([]byte{7}, 512*256)) {
		t.Fatal("wrong PCX pixels")
	}
}

func TestAtlasResidencyAndRelease(t *testing.T) {
	// Use distinct, linked-capable logical textures on one physical sheet.
	raw := compressed(bytes.Repeat([]byte{3}, 128*128))
	var first *Texture_WebGL2
	for n := 0; n < 65; n++ {
		frame := &Texture_WebGL2{width: 128, height: 128, page: &bopPage{compressed: raw}}
		if n == 0 {
			first = frame
		}
		sheet, x, y := bopPages.tile(frame)
		if sheet != bopPages.atlas || x != int32(n%8)*256 || y != int32(n%64/8)*256 {
			t.Fatal("atlas placement", x, y)
		}
		bopPages.tile(frame)
	}
	if bopPages.hits != 65 || bopPages.tiles != 65 {
		t.Fatal("cache hits")
	}
	_, x, y := bopPages.tile(first)
	if x != 256 || y != 0 || bopPages.tiles != 66 {
		t.Fatal("stale region")
	}
	if len(bopPages.resident(first)) == 0 {
		t.Fatal("standalone copy")
	}
	before := deletes
	bopEndMatch()
	if deletes-before != 2 || first.handle != 0 || first.page.slot != nil || bopPages.scratch != nil || bopPages.atlas != nil {
		t.Fatal("stale match resources")
	}
}

func TestPacing(t *testing.T) {
	p := bopPacer{automatic: true}
	for i := 0; i < 120; i++ {
		p.skip(i%5 == 0)
	}
	if !p.half || p.missed != 24 {
		t.Fatal("no fallback")
	}
	for i := 0; i < 480; i++ {
		p.skip(false)
	}
	if p.half || p.total != 600 || p.omitted != 240 {
		t.Fatal("recovery", p)
	}
	low := bopPacer{half: true}
	manual := bopPacer{}
	for i := 0; i < 120; i++ {
		if low.skip(false) != (i%2 == 1) || manual.skip(false) {
			t.Fatal("fixed pacing")
		}
	}
}

func TestPortraitBounds(t *testing.T) {
	screen := [4]int32{0, 0, 864, 486}
	bopPadding = 729
	defer func() { bopPadding = 0 }()
	full := bopPortraitClipRect(screen, screen)
	if full[3] != 1944 || bopScissorY(screen[3], full[1], full[3]) != 0 {
		t.Fatal("full-screen effect must reach both edges")
	}
	custom := [4]int32{20, 30, 80, 120}
	if bopPortraitClipRect(custom, screen) != custom || bopScissorY(486, 30, 120) != 1065 {
		t.Fatal("explicit sprite windows must remain anchored to the playfield")
	}
	for _, y := range []float32{600, -1050} {
		if bopOutside(100, y, 120, 90, 0, 1, 864, 486) {
			t.Fatal("culled an effect inside the expanded viewport")
		}
	}
	if !bopOutside(100, 860, 120, 90, 0, 1, 864, 486) {
		t.Fatal("effect outside portrait viewport")
	}
}

func TestViewportAndStrip(t *testing.T) {
	if !bopOutside(200, -30, 40, 20, 0, 1, 100, 100) || bopOutside(110, -20, -30, 30, 0, 1, 100, 100) ||
		bopOutside(10, 20, 30, 60, 0, 1, 100, 100) || !bopOutside(10, -105, 10, 30, 0, 1, 100, 100) {
		t.Fatal("sprite bounds")
	}
	tiles := bopTileStrip(nil, -2, 30, 10, 0, 10, 0, 10)
	if len(tiles) != 32*24-8 {
		t.Fatal("strip length")
	}
	for i := 0; i < 32; i++ {
		start := 24 * i
		if tiles[start] != float32((i-1)*10) || tiles[start+8] != float32((i-2)*10) {
			t.Fatal("tile order")
		}
		if i > 0 && (tiles[start-8] != tiles[start-12] || tiles[start-4] != tiles[start]) {
			t.Fatal("tile join")
		}
	}
}

func TestOverlapParity(t *testing.T) {
	// Compare the actual upstream predicate for both facings, fractional
	// coordinates, edge contact, misses, and non-uniform scales.
	for i := -120; i < 120; i++ {
		var a, b [8][4]float32
		for j := range a {
			x := float32(j * 3)
			a[j] = [4]float32{x, x / 3, x + 4, x + 1}
			b[j] = [4]float32{x / 2, x, x + 8, x + 6}
		}
		as, bs := [2]float32{1.5, .75}, [2]float32{.25, 1}
		ap, bp := [2]float32{float32(i) / 2, 1}, [2]float32{2, 0}
		for _, af := range []float32{-1, 1} {
			for _, bf := range []float32{-1, 1} {
				want := false
				for _, x := range a {
					for _, y := range b {
						if af < 0 {
							x[0], x[2] = -x[2], -x[0]
						}
						if bf < 0 {
							y[0], y[2] = -y[2], -y[0]
						}
						if x[0]*as[0]+ap[0] <= y[2]*bs[0]+bp[0] && y[0]*bs[0]+bp[0] <= x[2]*as[0]+ap[0] &&
							x[1]*as[1]+ap[1] <= y[3]*bs[1]+bp[1] && y[1]*bs[1]+bp[1] <= x[3]*as[1]+ap[1] {
							want = true
						}
						if af < 0 {
							x[0], x[2] = -x[2], -x[0]
						}
					}
				}
				if got := bopOverlap(a[:], as, ap, af, b[:], bs, bp, bf); got != want {
					t.Fatal("overlap mismatch", i, af, bf)
				}
			}
		}
	}
}
