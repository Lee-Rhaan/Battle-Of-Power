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
}

type bopPageCache struct {
	recent  list.List
	bytes   int
	limit   int
	scratch []byte
}

var bopPages = bopPageCache{limit: 64 << 20}

func bopPageSprite(s *Sprite, data []byte, pixels, stride int) bool {
	// Keep small frames and poorly compressible images on the eager path.
	if pixels < 128<<10 || pixels > 16<<20 || len(data) == 0 || len(data) > pixels/2 {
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
		c.recent.MoveToFront(p.slot)
		return nil
	}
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
