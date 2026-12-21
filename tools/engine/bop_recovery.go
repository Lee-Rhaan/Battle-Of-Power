package main

import "slices"

// Shared by humans and CPUs. Counts active simulation ticks, never render frames.
type bopRecoveryClock struct {
	outside, captured, abandoned int
	captureAge                   int
}

func bopRecoveryOwner(pn int) bool {
	return pn >= 0 && pn < len(sys.cgi) && bopRecoveryKeys[bop33Key(sys.cgi[pn].def)]
}

// A missing target normally installs an empty state with the previous pose and
// velocity. A just-created helper would keep displaying the owner's idle pose.
func (c *Char) bopReturnState() int32 {
	c.setBindTime(0)
	c.vel = [3]float32{}
	c.setCtrl(c.life > 0)
	if c.pos[1] < 0 {
		c.vel[1] = 2
		if c.life <= 0 {
			return 5050
		}
		return 50
	}
	c.setPosY(0, true)
	if c.life <= 0 {
		return 5150
	}
	return 0
}

// These specific intro props and the Yin-Yang effect can fall through
// to the fighter's standing state. Shadow clones have their own state graph.
func (c *Char) bopSpentProp() bool {
	if c.ss.no != 0 || c.ss.time < 1 || c.helperIndex <= 0 {
		return false
	}
	switch bop30Key(c) {
	case "hiruzen_edo":
		return c.ss.prevno == 1305
	case "minato_armor_broken", "sasuke", "sasuke_rinnegan_vegetto", "sasuke_akatsuki_kimisei":
		return c.ss.prevno == 191
	}
	return false
}

// These paired sequences use authored target states longer than the
// normal failsafe. Match both sides, so interrupting the attacker still
// releases the victim. The independent age limit also covers broken loops.
func (c *Char) bopCinematic() bool {
	pn := c.ss.sb.playerNo
	if pn == c.playerNo || !bopRecoveryOwner(pn) || len(sys.chars[pn]) == 0 {
		return false
	}
	owner := sys.chars[pn][0]
	if owner.life <= 0 || owner.ss.sb.playerNo != pn || owner.ss.moveType == MT_H {
		return false
	}
	return bopCapturePair(bop30Key(owner), owner.ss.no, c.ss.no)
}

type bopCaptureRange struct {
	first, last, victimFirst, victimLast int32
}

var bopLongThrows = map[string][]bopCaptureRange{
	"aizen":                   {{3001, 3001, 3606, 3606}},
	"as_nodt":                 {{3603, 3603, 3605, 3605}, {103001, 103005, 103010, 103011}},
	"boruto_sage":             {{3004, 3006, 3092, 3092}, {3503, 3507, 3550, 3550}},
	"gaara_kimisei":           {{3001, 3007, 3080, 3081}},
	"hashirama":               {{3010, 3010, 3006, 3009}, {3010, 3010, 3031, 3034}},
	"ichigo_fullbring_bankai": {{3000, 3001, 3025, 3026}},
	"itachi":                  {{1501, 1501, 1505, 1505}},
	"itachi_salah":            {{1501, 1501, 1505, 1505}},
	"janemba_knightmare":      {{3000, 3013, 3100, 3130}},
	"jiren":                   {{3003, 3003, 3012, 3012}},
	"luffy":                   {{73010, 73010, 73011, 73019}},
	"master_roshi_definitive": {{1301, 1301, 1310, 1310}},
	"renji":                   {{3001, 3001, 3020, 3021}, {3051, 3051, 3070, 3070}},
	"reverse_flash_kimisei":   {{3000, 3009, 3050, 3054}},
	"sagat":                   {{2703, 2703, 26033, 26033}},
	"shisui_salah":            {{2001, 2002, 2040, 2040}},
	"sonic_2017x":             {{3201, 3203, 3250, 3251}},
	"sukuna_heian":            {{11050, 11050, 11052, 11052}},
	"sukuna_shibuya":          {{11050, 11050, 11052, 11052}},
	"ulquiorra_petamynx":      {{3001, 3001, 3020, 3021}},
	"tsunade_babydesu":        {{3000, 3005, 3101, 3102}},
}

func bopCapturePair(key string, source, target int32) bool {
	for _, r := range bopLongThrows[key] {
		if source >= r.first && source <= r.last && target >= r.victimFirst && target <= r.victimLast {
			return true
		}
	}
	return false
}

func (c *Char) bopStagedPosition() bool {
	// Tsunade deliberately moves below the floor before striking. Only
	// tolerate this while her opponent is actually in the paired state.
	if c.ss.no < 3001 || c.ss.no > 3005 || bop30Key(c) != "tsunade_babydesu" {
		return false
	}
	// The falling sequence in action 3004 lasts 408 ticks.
	if c.ss.time > 300 && (c.ss.no != 3004 || c.ss.time > 408) {
		return false
	}
	e := c.p2()
	return e != nil && e.ss.sb.playerNo == c.playerNo && e.bopCinematic()
}

// Called only for a live, matched cinematic. Both attacks park the
// opponent outside the stage and restore their position in the script.
func (c *Char) bopStagedTarget(pn int) bool {
	switch c.ss.no {
	case 3092:
		return c.ss.time <= 200 && bop30Key(sys.chars[pn][0]) == "boruto_sage"
	case 3012:
		return c.ss.time <= 300 && bop30Key(sys.chars[pn][0]) == "jiren"
	}
	return false
}

// Kaeru remains active after Jiraiya resumes fighting. Only the live
// retain-target helper can release the transformed victim at tick 900.
func (c *Char) bopFrogCapture(pn int) bool {
	if c.ss.no < 1682 || c.ss.no > 1685 || !bopRecoveryOwner(pn) || len(sys.chars[pn]) == 0 {
		return false
	}
	owner := sys.chars[pn][0]
	if owner.life <= 0 || bop30Key(owner) != "jiraiya" {
		return false
	}
	for _, h := range sys.chars[pn][1:] {
		if h != nil && h.helperId == 1611 && h.ss.no == 1612 && h.ss.time <= 900 &&
			!h.csf(CSF_destroy) && slices.Contains(h.targets, c.id) {
			return true
		}
	}
	return false
}

func (c *Char) bopRecoveryTick() {
	if c.bopSpentProp() {
		c.destroySelf(false, true, false)
		return
	}
	if c.helperIndex != 0 || c.hitPause() || sys.supertime > 0 || sys.pausetime > 0 {
		return
	}
	w := &c.bopRecovery
	pn := c.ss.sb.playerNo
	foreign := pn != c.playerNo
	affected := bopRecoveryOwner(pn) || foreign && bopRecoveryOwner(c.playerNo)
	if !affected || sys.roundState() != 2 || c.life <= 0 {
		*w = bopRecoveryClock{}
		return
	}
	if !foreign && c.bopStaleTrail() {
		c.aimg.time = 0
	}
	height := Max(float32(240), sys.gameHeight)
	y := c.pos[1] * c.localscl
	outside := y < -height*1.6 || y > height*.5
	if outside && !foreign && c.bopStagedPosition() {
		outside = false
	}
	// Both Itachi variants release state 1505 at tick 1600.
	w.captureAge = bopCountWhile(w.captureAge, foreign)
	if foreign && c.bopFrogCapture(pn) {
		w.captured, w.abandoned = 0, 0
	} else if foreign && c.bopCinematic() {
		w.captured = 0
		if outside && c.bopStagedTarget(pn) {
			outside = false
		}
	}
	if !w.stalled(outside, foreign, c.bindTime != 0, pn) {
		return
	}
	*w = bopRecoveryClock{}
	if outside && c.localscl > 0 {
		c.setPosY(-48/c.localscl, true)
	}
	c.selfState(c.bopReturnState(), -1, -1, 1, "")
}

func (c *Char) bopStaleTrail() bool {
	return c.ss.no == 0 && c.ss.time >= 8 && c.ctrl() && c.aimg != nil && c.aimg.time < 0
}

func bopCountWhile(count int, active bool) int {
	if active {
		return count + 1
	}
	return 0
}

// Leave normal launches and throws alone. Count across state changes since
// a lost victim can cycle between multiple borrowed states.
func (w *bopRecoveryClock) stalled(outside, foreign, bound bool, pn int) bool {
	w.outside = bopCountWhile(w.outside, outside)
	w.captured = bopCountWhile(w.captured, foreign)
	w.abandoned = bopCountWhile(w.abandoned, foreign && !bound && bopOwnerReleased(pn))
	limit := 120
	if bound {
		limit = 360
	}
	return w.outside >= limit || w.abandoned >= 120 || w.captured >= 720 || w.captureAge >= 1700
}

func bopOwnerReleased(pn int) bool {
	if pn < 0 || pn >= len(sys.chars) || len(sys.chars[pn]) == 0 {
		return true
	}
	owner := sys.chars[pn][0]
	return owner.life <= 0 || owner.ss.moveType == MT_I && owner.ctrl()
}

// A helper cannot issue RemoveExplod after it has gone away. Keep timed effects
// and finite animation tails alive, even when their spawner has disappeared.
func (e *Explod) bopOrphaned(parent *Char) bool {
	return parent == nil && e.time >= 12 &&
		(e.removetime == -1 || e.removetime == -2 && e.anim != nil && e.anim.totaltime < 0) &&
		bopRecoveryOwner(e.playerno)
}

func bopStateExists(pn int, no int32) bool {
	_, exists := sys.cgi[pn].states[no]
	return exists
}

// ChangeAnim2 borrows the attacker's timing, offsets and collision boxes.
// The defender may store the required hit pose in a completely different
// sprite group. Resolve just the image, without changing either AIR table.
func (a *Animation) bopReactionSprite(group, number int32) *Sprite {
	// Crocodile's throw 1306 uses five local group-5 hit poses.
	if group == 5 && a.bopSandThrow() {
		group = 5030
	}
	// Oetsu's victim action 670 uses his local airborne hit id.
	if group == 5 && number == 97 && len(a.frames) == 1 && a.frames[0].Yoffset == 17 {
		group = 5030
	}
	// Grimmjow's tumbling victim action requests 5120,0 with a 270
	// degree rotation. Look up the victim's own get-up drawing first.
	if group < 5000 || group > 5089 && group != 5100 && group != 5120 && group != 5200 {
		// Custom transformations can deliberately supply a helper instead.
		return nil
	}
	for _, action := range [...]int32{group, group / 10 * 10, 5000} {
		if pose := a.bopReactions.anims[action]; pose != nil {
			if spr := a.bopFirstPose(pose); spr != nil {
				return spr
			}
		}
	}
	return nil
}

func (a *Animation) bopFirstPose(pose *Animation) *Sprite {
	for i := range pose.frames {
		f := &pose.frames[i]
		g, n := f.Group, f.Number
		if f.Time == 0 || g == -1 || n == -1 {
			continue
		}
		if pair, ok := a.remap[g][n]; ok {
			g, n = pair[0], pair[1]
		}
		if spr := a.sff.GetSprite(uint16(g), uint16(n)); spr != nil {
			return spr
		}
	}
	return nil
}

// Akuma 1205 has 73 zero-time copies of the first kick before a timed
// element and an indefinite hold. UpdateSprite skips the first draw for
// this layout. Prime only the picture, leaving the element clock intact.
func (a *Animation) bopSpinStart() {
	if a.sff == nil || a.spr != nil || a.totaltime != -1 || len(a.frames) < 74 {
		return
	}
	for i, frame := range a.frames[:74] {
		if frame.Group != 1205 || frame.Number != 5 || (i < 73 && frame.Time != 0) {
			return
		}
	}
	if a.frames[73].Time > 0 {
		a.spr = a.bopFirstPose(a)
	}
}

func (a *Animation) bopSandThrow() bool {
	if len(a.frames) != 5 {
		return false
	}
	for i, n := range [...]int32{0, 6, 15, 3, 5} {
		f := a.frames[i]
		if f.Group != 5 || f.Number != n || f.Time != [5]int32{2, 6, 6, 6, -1}[i] {
			return false
		}
	}
	return true
}
