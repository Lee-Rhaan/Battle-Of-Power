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
