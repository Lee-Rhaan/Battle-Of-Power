package main

import (
	"container/list"
	"fmt"
)

// Large BOP2 sprites stay compressed until first draw. Only the render thread
// touches the list or GL. Linked sprites share the same texture and page.
type bopPage struct {
	compressed []byte
	stride     int
	slot       *list.Element
	tile       int
}

type bopPageCache struct {
	recent              list.List
	bytes               int
	limit               int
	scratch             []byte
	atlas               *Texture_WebGL2
	cells               [64]*bopPage
	cursor              int
	hits, misses, tiles int
}

var bopPages = bopPageCache{limit: 64 << 20}

func bopPageSprite(s *Sprite, data []byte, pixels, stride int) bool {
	// Keep small frames and poorly compressible images on the eager path.
	if pixels < 16<<10 || pixels > 16<<20 || len(data) == 0 || len(data) > pixels/2 {
		return false
	}
	width, height := int32(s.Size[0]), int32(s.Size[1])
	sys.mainThreadTask <- func() {
		s.Tex = &Texture_WebGL2{
			width: width, height: height, depth: 8,
			page: &bopPage{compressed: data, stride: stride},
		}
	}
	return true
}

// Return pixels only on a miss. The caller uploads on the unit it just
// selected, so a late upload cannot clobber a shader's other samplers.
func (c *bopPageCache) resident(t *Texture_WebGL2) []byte {
	p := t.page
	if p == nil {
		return nil
	}
	if p.slot != nil {
		c.hits++
		c.recent.MoveToFront(p.slot)
		return nil
	}
	c.misses++
	pixels := c.decode(t)
	n := len(pixels)
	// A shader may sample several sprites in a single draw. Keep the
	// last three alive even for maximal (16 MiB) records.
	for c.bytes+n > c.limit && c.recent.Len() > 3 {
		old := c.recent.Remove(c.recent.Back()).(*Texture_WebGL2)
		c.bytes -= int(old.width) * int(old.height)
		glDeleteTexture(old.handle)
		old.handle, old.page.slot = 0, nil
	}
	textureSerialNumber++
	t.handle, t.serial = glGenTexture(), textureSerialNumber
	p.slot = c.recent.PushFront(t)
	c.bytes += n
	return pixels
}

func (c *bopPageCache) decode(t *Texture_WebGL2) []byte {
	p := t.page
	n := int(t.width) * int(t.height)
	// glTexImage2D consumes the pixels synchronously. Reuse one buffer
	// across cache misses instead of allocating a full image on every draw.
	if cap(c.scratch) < n {
		c.scratch = make([]byte, n)
	}
	pixels := c.scratch[:n]
	var err error
	if p.stride > 0 {
		err = bopDecodePCX(pixels, p.compressed, int(t.width), p.stride)
	} else {
		_, err = bopInflateInto(p.compressed, pixels)
	}
	if err != nil {
		// Published records are checked at build time and on transfer.
		// Fail closed on a corrupt frame without aborting the entire match.
		LogMessage("Invalid indexed sprite: %v", err)
		clear(pixels)
	}
	return pixels
}

// One 4 MiB R8 texture holds 64 indexed frames. A hit needs only a
// coordinate change. Custom shaders and copies still use full textures.
func (c *bopPageCache) tile(t *Texture_WebGL2) (*Texture_WebGL2, int32, int32) {
	if c.atlas == nil {
		c.atlas = gfx.newTexture(2048, 2048, 8, false).(*Texture_WebGL2)
		c.atlas.SetData(nil)
	}
	p := t.page
	hit := c.cells[p.tile] == p
	if !hit {
		p.tile = c.cursor
		c.cursor = (c.cursor + 1) % len(c.cells)
		c.cells[p.tile] = p
	}
	x, y := int32(p.tile%8)*256, int32(p.tile/8)*256
	if !hit {
		c.tiles++
		c.atlas.SetSubData(c.decode(t), x, y, t.width, t.height, t.width)
	} else {
		c.hits++
	}
	return c.atlas, x, y
}

func bopPageStats() string {
	return fmt.Sprintf("%d,%d,%d", bopPages.hits, bopPages.misses, bopPages.tiles)
}

// Drop strong references to previous fighters even on a cancelled match.
// Reused SFFs retain compressed data and can fault pages back in.
func bopEndMatch() {
	c := &bopPages
	for e := c.recent.Front(); e != nil; e = e.Next() {
		t := e.Value.(*Texture_WebGL2)
		glDeleteTexture(t.handle)
		t.handle, t.page.slot = 0, nil
	}
	if c.atlas != nil {
		glDeleteTexture(c.atlas.handle)
	}
	*c = bopPageCache{limit: 64 << 20}
	bopFastMu.Lock()
	clear(bopFastMap)
	bopFastList.Init()
	bopFastBytes = 0
	bopFastMu.Unlock()
}

// Decode PCX scanlines with the native row truncation and padding rules.
// A short stream or zero-length run must never spin on the render thread.
func bopDecodePCX(dst, src []byte, width, stride int) error {
	if width <= 0 || stride < width || len(dst)%width != 0 {
		return fmt.Errorf("invalid PCX dimensions")
	}
	// Some legacy frames omit the end of a transparent scanline.
	// The original decoder repeats the last byte on exhaustion. For zero,
	// bulk fill the remaining pixels without ever rereading the stream.
	zeroTail := len(src) > 0 && src[len(src)-1] == 0
	for len(dst) > 0 {
		x := 0
		for x < stride {
			if len(src) == 0 {
				if zeroTail {
					clear(dst[min(x, width):])
					return nil
				}
				return fmt.Errorf("short PCX row")
			}
			n, value := 1, src[0]
			src = src[1:]
			if value >= 0xc0 {
				n = int(value & 63)
				if len(src) == 0 || n == 0 {
					return fmt.Errorf("invalid PCX run")
				}
				value, src = src[0], src[1:]
			}
			for i := x; i < min(width, x+n); i++ {
				dst[i] = value
			}
			x += n
			if x >= width && len(dst) == width {
				return nil
			}
		}
		dst = dst[width:]
	}
	return nil
}
