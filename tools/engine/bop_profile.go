package main

// Specifications come from the installed scripts. Records are observations
// of complete sequences, keyed separately for each form, including form zero.
type bopSpec struct{ animation, cost, damage, avatar int32 }
type bopSlot struct{ form, state int32 }
type bopRecord struct {
	attempts, hits, blocks, interrupted, airTries, airHits                   int32
	near, far, height, startup, lastBox, duration, damage, meter, followFrom int32
}

type bopTiming struct {
	start, last, duration, reach, height, cost, damage int32
}

type bopBook struct {
	episode         bopEpisode
	endHP, endPower int32
	key             string
	timings         map[int32]bopTiming
	records         map[bopSlot]bopRecord
}

// Use the installed AIR and the root's actual scale. A missing or dynamic
// animation cannot supply a reliable deadline. Never invent one from its id.
func bopTimingFor(c *Char, s bopSpec) bopTiming {
	v := bopTiming{cost: s.cost, damage: s.damage}
	a := c.gi().animTable.anims[s.animation]
	if s.animation <= 0 || a == nil {
		return v
	}
	for _, frame := range a.frames {
		if frame.Time < 0 || v.duration > 600 {
			v.duration = 0
			break
		}
		if len(frame.Clsn1) > 0 && frame.Time > 0 {
			v.activeFrame(c, frame)
		}
		v.duration += frame.Time
	}
	return v
}

func (b *bopBook) init(c *Char, key string) {
	b.key = key
	b.records = make(map[bopSlot]bopRecord, len(bopRecords[key]))
	for slot, r := range bopRecords[key] {
		if stance := bopSpecs[key][slot.state].avatar; stance > 0 {
			if _, exists := bopRecords[key][bopSlot{stance, slot.state}]; exists && slot.form != stance {
				continue
			}
			slot.form = stance
		}
		b.records[slot] = r
	}
	b.timings = make(map[int32]bopTiming, len(bopSpecs[key]))
	for n, s := range bopSpecs[key] {
		v := bopTimingFor(c, s)
		v.cost = max(v.cost, bop33Routes[key][n].cost)
		b.timings[n] = v
	}
}

func (b *bopBook) lookup(form, n int32) (bopTiming, bopRecord) {
	v, r := b.timings[n], b.records[bopSlot{max(0, form), n}]
	// Observed multistate timing can extend past the opening animation.
	if r.startup > 0 && (v.start == 0 || r.attempts >= 3) {
		v.start = r.startup
	}
	if r.duration > 0 && r.attempts >= 2 {
		v.duration = r.duration
		v.last = max(v.last, r.lastBox)
	}
	if r.hits >= 2 && r.damage > 0 {
		v.damage = r.damage
	}
	if v.cost > 0 && r.attempts >= 2 {
		v.cost = max(v.cost, r.meter)
	}
	return v, r
}

// Avatar actions can be entered from a positive stance state, bypassing
// the ordinary command catalog. Classify only compiled avatar controllers.
func bopCombatKind(key string, n int32) string {
	if kind := bop29Profiles[key][n]; kind != "" {
		return kind
	}
	if bopSpecs[key][n].avatar == 0 {
		return ""
	}
	switch n {
	case 34100, 34200, 40900, 2800, 35700, 22208, 39700:
		return "super"
	}
	return "special"
}

// Use an active stance or a real script variable, never merely the last
// transformation button pressed. A failed transformation must not stick.
func bopStance(c *Char, key string, form int32) int32 {
	if c.ss.sb.playerNo != c.playerNo {
		return form
	}
	n := c.ss.no
	if stance := bopSpecs[key][n].avatar; stance > 0 {
		return stance
	}
	switch key {
	case "kaido":
		if n >= 22201 && n <= 22299 && n != 22210 {
			return 22201
		}
	case "kakashi", "itachi", "sasuke", "naruto":
		switch n {
		case 39001, 35001, 33000, 40000, 2001:
			if key == "itachi" || n != 2001 {
				return n
			}
		}
	}
	return form
}

func (r bopRecord) reliability(air bool) int32 {
	tries, hits := r.attempts, r.hits
	if air {
		tries, hits = r.airTries, r.airHits
	} else {
		tries -= r.airTries
		hits -= r.airHits
	}
	if tries < 2 {
		return 0
	}
	// A sample of two cannot dominate a form unlock or a clean punish.
	return (180*hits-55*tries)/(tries+4) - (85*r.interrupted+50*r.blocks)/(r.attempts+4)
}

func (s *bopStrategy) reachScore(v bopTiming, r bopRecord, m bopMove) int32 {
	d := &s.duel
	distance := s.exchange.distance
	closing := Clamp(d.approach*float32(min(8, v.start)), float32(-32), float32(32))
	if r.hits+r.blocks >= 3 && distance-closing > float32(r.far+22) {
		return -165
	}
	if d.airborne && v.height > 0 && d.altitude > float32(max(v.height, r.height)+24) && !m.projectile {
		return -155
	}
	if m.direct && !m.projectile && v.reach > 0 && d.gap-closing > float32(v.reach+10) {
		return -120
	}
	if r.hits >= 2 && distance >= float32(r.near-10) && distance <= float32(r.far+10) {
		return 55
	}
	return 0
}

func (s *bopStrategy) stanceBonus(n int32, m bopMove, v bopTiming) int32 {
	d := &s.duel
	switch s.book.key {
	case "kaido":
		if s.form == 22201 {
			return d.dragonChoice(n)
		}
	case "luffy":
		if s.form == 4 && (m.throw && d.gap < 28 || v.reach > 65 && d.gap > 40) {
			return 135
		}
	case "goku_dbs", "vegeta", "ichigo":
		if s.form > 0 && (m.projectile && d.gap > 80 || v.start > 0 && v.start <= 9 && d.gap < 35) {
			return 105
		}
	}
	return 0
}

func (d *bopDuel) dragonChoice(n int32) int32 {
	switch {
	case n == 22208 && d.gap >= 115:
		return 225
	case n == 222088 && (d.airborne || d.approach > 2):
		return 165
	case n == 224259 && d.gap < 45:
		return 170
	case n == 222077 && d.gap > 140:
		return 115
	case n == 22211 && d.gap >= 35 && d.gap < 90:
		return 115
	}
	return 0
}

func (v *bopTiming) activeFrame(c *Char, frame AnimFrame) {
	if v.start == 0 {
		v.start = v.duration + 1
	}
	v.last = v.duration + frame.Time
	for _, box := range frame.Clsn1 {
		v.reach = max(v.reach, int32(box[2]*c.size.xscale))
		v.height = max(v.height, int32(-box[1]*c.size.yscale))
	}
}

// Match getClsn(1) without copying the box slice in the normal case.
// The native accessor still owns every TransformClsn override.
func bopActiveBox(c *Char) bool {
	if len(c.clsnOverrides) > 0 {
		return len(c.getClsn(1)) > 0
	}
	frame := c.curFrame
	if c.minus < 2 && c.anim != nil {
		frame = c.anim.CurrentFrame()
	}
	return frame != nil && len(frame.Clsn1) > 0
}
