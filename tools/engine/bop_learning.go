package main

// Match-local evidence is private to this fighter. Episodes retain the
// initiating state across multi-part attacks. No global data or RNG writes.
type bopEpisode struct {
	slot                                                    bopSlot
	start, distance, height, first, last, follow, hp, power int32
	air, hit, blocked                                       bool
}

func (b *bopBook) watch(c, e *Char, p *bopStrategy) {
	t := p.exchange.clock
	a := &b.episode
	if a.slot.state != 0 {
		switch {
		case c.ss.moveType == MT_H:
			b.settle(t, true)
		case c.ss.moveType == MT_I && c.ctrl():
			b.settle(t, false)
		case t-a.start > 480:
			*a = bopEpisode{}
		}
	}
	if c.ss.moveType != MT_A {
		return
	}
	if a.slot.state == 0 {
		*a = bopEpisode{slot: bopSlot{max(0, p.form), c.ss.no}, start: t, hp: e.life, power: c.getPower(),
			distance: int32(p.exchange.distance), height: int32(p.duel.altitude), air: p.duel.airborne}
		if p.reading.confirmed {
			a.follow = p.reading.source
		}
	}
	age := t - a.start + 1
	if bopActiveBox(c) {
		if a.first == 0 {
			a.first = age
		}
		a.last = age
	}
	a.hit = a.hit || c.moveHit() > 0
	a.blocked = a.blocked || c.moveGuarded() > 0
	b.endHP, b.endPower = e.life, c.getPower()
}

func (b *bopBook) settle(t int32, interrupted bool) {
	a := b.episode
	b.episode = bopEpisode{}
	if _, ok := b.timings[a.slot.state]; !ok || (!interrupted && !a.hit && !a.blocked && a.first == 0) {
		return
	}
	r := b.records[a.slot]
	r.attempts++
	r.interrupted += Btoi(interrupted)
	r.airTries += Btoi(a.air)
	r.airHits += Btoi(a.air && a.hit)
	r.blocks += Btoi(a.blocked && !a.hit)
	if a.hit || a.blocked {
		if r.near == 0 || a.distance < r.near {
			r.near = a.distance
		}
		r.far = max(r.far, a.distance)
		r.height = max(r.height, a.height)
	}
	if a.hit {
		r.hits++
		r.damage = bopSmooth(r.damage, max(0, a.hp-b.endHP))
		if a.follow > 0 {
			r.followFrom = a.follow
		}
	}
	if !interrupted {
		r.duration = bopSmooth(r.duration, t-a.start)
		r.lastBox = bopSmooth(r.lastBox, a.last)
	}
	r.startup = bopSmooth(r.startup, a.first)
	r.meter = bopSmooth(r.meter, max(0, a.power-b.endPower))
	b.records[a.slot] = r
}

func bopSmooth(old, value int32) int32 {
	if value <= 0 {
		return old
	}
	if old <= 0 {
		return value
	}
	return (old*3 + value + 2) / 4
}

// A hold or dash can start as idle and resolve to a different attack id.
// Remember only the immediately preceding, non-controllable windup. Do
// not gate the internal release (which would strand the fighter mid-move).
type bopWindup struct {
	previous, entry, strike int32
	waiting                 bool
}

func (w *bopWindup) observe(c *Char) {
	if c.ss.moveType == MT_A && w.waiting && c.ss.prevno == w.previous {
		w.entry, w.strike = w.previous, c.ss.no
	}
	w.previous = c.ss.no
	w.waiting = c.ss.moveType == MT_I && !c.ctrl() && (c.ss.no == 60 || c.ss.no >= 200) && !c.inGuardState()
}

func (p *bopStrategy) repeatedWindup(c *Char, n int32) bool {
	w, o := p.windup, &p.duel.opening
	if w.entry != n || w.strike != o.state || !c.ctrl() || c.ss.stateType == ST_A || p.reading.confirmed {
		return false
	}
	if o.run < 2 && o.hit {
		return false
	}
	return p.exchange.quiet <= 12 && o.recovering(o.state, p.exchange.clock)
}
