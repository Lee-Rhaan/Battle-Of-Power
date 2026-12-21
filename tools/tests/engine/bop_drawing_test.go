//go:build js && wasm

package main

import "testing"

func TestMatchBorrowedReaction(t *testing.T) {
	hit := &Sprite{Group: 5, Number: 2}
	mapped := &Sprite{Group: 8, Number: 1}
	exact := &Sprite{Group: 5032, Number: 20}
	archive := &Sff{sprites: map[[2]uint16]*Sprite{{5, 2}: hit, {8, 1}: mapped}}
	air := &AnimationTable{anims: map[int32]*Animation{
		5030: {frames: []AnimFrame{{Group: -1, Time: 2}, {Group: 5, Number: 2, Time: -1}}},
	}}
	frame := AnimFrame{Group: 5032, Number: 20, Time: 4, Yoffset: 17}
	pose := &Animation{sff: archive, frames: []AnimFrame{frame}}
	draw := func(want *Sprite) {
		t.Helper()
		pose.newframe = true
		pose.UpdateSprite()
		if pose.spr != want || pose.frames[0].Time != 4 || pose.frames[0].Yoffset != 17 {
			t.Fatalf("incorrect reaction %v, expected %v", pose.spr, want)
		}
	}
	draw(nil)
	pose.bopReactions = air
	draw(hit)
	pose.remap = RemapPreset{5: {2: {8, 1}}}
	draw(mapped)
	archive.sprites[[2]uint16{5032, 20}] = exact
	draw(exact)
	pose.frames[0].Group, pose.frames[0].Number = 5120, 0
	air.anims[5120] = air.anims[5030]
	draw(mapped)
	for _, group := range []int32{-1, 16383, 3000} {
		pose.frames[0].Group = group
		draw(nil)
	}
}

func TestMatchSpinStart(t *testing.T) {
	spr := &Sprite{Group: 1205, Number: 5}
	archive := &Sff{sprites: map[[2]uint16]*Sprite{{1205, 5}: spr}}
	a := &Animation{sff: archive, frames: make([]AnimFrame, 75), totaltime: -1}
	for i := range a.frames {
		a.frames[i] = AnimFrame{Group: 1205, Number: 5}
	}
	a.frames[73].Time = 2
	a.frames[74].Time = -1
	a.frames[0].Group = -1
	a.bopSpinStart()
	if a.spr != nil {
		t.Fatal("intentional blank was replaced")
	}
	a.frames[0].Group = 1205
	a.bopSpinStart()
	if a.spr != spr || a.curelem != 0 || a.curtime != 0 {
		t.Fatal("lost opening kick or changed AIR timing")
	}
}

func TestMatchFrogTarget(t *testing.T) {
	c, v := matchScript(t, "jiraiya")
	h := newChar(0, 1)
	sys.chars[0] = append(sys.chars[0], h)
	h.helperId, h.ss.no, h.targets = 1611, 1612, []int32{v.id}
	v.ss.no, v.ss.sb = 1684, c.gi().states[1684]
	v.setCtrl(false)
	for i := int32(0); i <= 900; i++ {
		h.ss.time = i
		v.bopRecoveryTick()
	}
	if v.ss.no != 1684 || v.ctrl() {
		t.Fatal("released before the transformation helper could restore the fighter")
	}
	h.targets[0] = v.id + 1
	if v.bopFrogCapture(0) {
		t.Fatal("wrong target retained")
	}
	h.targets[0] = v.id
	h.setCSF(CSF_destroy)
	if v.bopFrogCapture(0) {
		t.Fatal("destroyed helper retained target")
	}
}
