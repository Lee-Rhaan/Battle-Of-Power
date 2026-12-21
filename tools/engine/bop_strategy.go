package main

// Move traits come from the fighter's own state controllers. Only direct,
// close-range hits can be called misses here. Helpers can connect much later.
type bopMove struct {
	id                        int32
	throw, projectile, direct bool
	scoreKey                  string
}

type bopAttempt struct {
	state, band, end     int32
	hit, blocked, missed bool
}

type bopStrategy struct {
	windup                              bopWindup
	book                                bopBook
	reading                             bopOpportunityRead
	duel                                bopDuel
	finisher                            bopFinisher
	exchange                            bopExchange
	committed, commitTick               int32
	enemy, lastTick, form               int32
	active                              bool
	history                             [8]bopAttempt
	seed                                uint32
	band                                int32
	guarding, airborne, danger, opening bool
	moves                               map[int32]bopMove
}

func bopDistance(gap float32) int32 {
	if gap < 48 {
		return 0
	}
	if gap < 115 {
		return 1
	}
	return 2
}

// The newest entry stays active through hit pause and multi-hit ticks.
// Interruptions, borrowed states and late projectiles aren't scored as whiffs.
func (p *bopStrategy) observe(n, tick int32, own, hit, blocked bool) {
	last := &p.history[0]
	if p.active && (!own || n != last.state) {
		m := p.moves[last.state]
		last.missed = own && m.direct && !m.projectile && !last.hit && !last.blocked
		p.active = false
	}
	if !own || p.moves[n].id == 0 {
		return
	}
	if !p.active {
		copy(p.history[1:], p.history[:len(p.history)-1])
		*last = bopAttempt{state: n, band: p.band}
		p.active = true
	}
	last.end = tick
	last.hit = last.hit || hit
	last.blocked = last.blocked || blocked
}

func (p *bopStrategy) rest(i int, tick int32) int32 {
	a := p.history[i]
	if a.state == 0 {
		return 0
	}
	wait := int32(42)
	if a.missed || a.blocked {
		wait += 24
	}
	if i > 0 {
		wait = 32
	}
	if tick-a.end >= wait {
		return 0
	}
	return p.moves[a.state].id
}

// Bounded match memory. Prefer a different opener even after success, and
// revisit a failed move when distance changes or the evidence gets old.
func (p *bopStrategy) score(n, tick int32) int32 {
	m := p.moves[n]
	var score int32
	if m.throw {
		if p.airborne || p.band > 0 {
			score -= 250
		} else if p.guarding {
			score += 250
		}
	}
	if m.projectile && p.band == 2 {
		score += 135
	}
	if m.direct && p.opening && p.band == 0 {
		score += 90
	}
	for i, a := range p.history {
		if a.state != n || tick-a.end >= 480 {
			continue
		}
		weight := (480 - tick + a.end) / 6
		score -= weight
		if i < 2 && tick-a.end < 180 {
			score -= 170
		}
		if a.band != p.band {
			continue
		}
		switch {
		case a.hit:
			score += weight / 2
		case a.blocked || a.missed:
			score -= weight * 2
		}
	}
	return score
}

// A local mix keeps replayable decisions independent of Go map iteration.
// It never consumes the engine RNG used for damage and native commands.
func (p *bopStrategy) mix(n, tick int32) int32 {
	v := p.seed ^ uint32(n)*2654435761 ^ uint32(tick/12)*2246822519
	v ^= v >> 16
	v *= 2246822519
	v ^= v >> 13
	return int32(v % 127)
}

func (p *bopStrategy) bias(n int32, kind int, tick int32) int32 {
	score := p.mix(n, tick)
	switch kind {
	case 0, 2:
		if p.danger {
			score -= 320
		}
	case 3:
		if p.danger {
			score += 195
		}
	case 1, 5:
		score += p.score(n, tick)
		// Weigh legal ranged punishers while an opponent charges. Avoid
		// selecting a move which the neutral tempo gate would decline.
		if p.exchange.charging && p.band == 2 && p.moves[n].projectile {
			score += 225
		}
		if p.exchange.repeat(n) || p.duel.opening.recovering(n, p.exchange.clock) {
			score -= 620
		}
		if p.form > 0 && p.opening {
			score += 85
		}
	}
	return score + p.duel.adjustment(p.moves[n], kind) + p.evaluate(n, kind)
}

func bopStrategyTick(c *Char, m *bop29Memory, e *Char, tick int32, own, paused bool) {
	if paused || e == nil || c.getAILevel() <= 0 {
		return
	}
	p := &m.plan
	key := bop30Key(c)
	if p.moves == nil || p.enemy != e.id || tick < p.lastTick {
		*p = bopStrategy{enemy: e.id, moves: bopMoves[key], seed: uint32(bop30Sequence) ^ uint32(c.id)*3266489917}
		p.book.init(c, key)
	}
	p.lastTick = tick
	p.form = bopStance(c, key, m.bop41Form)
	p.exchange.sample(c, e)
	if own && c.mapArray["bop33_safe"] == 0 {
		p.finisher.observe(c.ss.no, bop29Kind(c), p.exchange.clock)
		p.duel.read(c, e, p, int(m.bop30Strategy))
		p.windup.observe(c)
		p.book.watch(c, e, p)
		p.assess(c, e)
	} else {
		p.duel = bopDuel{stagger: p.duel.stagger}
		p.reading = bopOpportunityRead{}
		p.book.episode = bopEpisode{}
		p.windup = bopWindup{}
		c.mapArray["bop11_reset"] = 0
	}
	p.band = bopDistance(p.exchange.distance)
	p.airborne = e.ss.stateType == ST_A
	p.guarding = e.inGuardState()
	p.danger = e.ss.moveType == MT_A && p.band < 2
	p.opening = e.ss.moveType == MT_H || (!e.ctrl() && e.ss.moveType == MT_I && !p.guarding)
	p.observe(c.ss.no, tick, own && c.ss.moveType != MT_H, c.moveHit() > 0, c.moveGuarded() > 0)
	c.mapArray["bop8_last"] = float32(p.rest(0, tick))
	c.mapArray["bop8_previous"] = float32(p.rest(1, tick))
	if !own || tick%3 != 0 {
		return
	}
	for _, n := range bopAlternatives[key] {
		move := p.moves[n]
		score := Max(int32(1), 220+p.score(n, tick)+p.mix(n, tick)+p.duel.adjustment(move, 5)+p.evaluate(n, 5))
		c.mapArray[move.scoreKey] = float32(score*1024 + move.id)
	}
}

func bopGoalCost(c *Char, key string, n, cost int32) int32 {
	if key == "sanji" && n == 900 && c.life*2 <= c.lifeMax {
		return 1000
	}
	if discount := bopDiscounts[key][n]; discount > 0 {
		return Max(int32(0), cost-c.varGet(2).ToI()*discount)
	}
	return cost
}

// A ready probe has no meter gate. If the form or another prerequisite
// changes while saving, abandon the stale goal and let other moves compete.
func bopGoalExpired(c *Char, m *bop29Memory, tick int32, r bop33Route) bool {
	if m.bop40Goal <= 0 {
		return false
	}
	ready := int32(c.mapArray[r.ready])
	return m.bop41Since > m.bop40Started || m.bop31FormAt > m.bop40Started ||
		(c.ctrl() && tick+1-ready > 240)
}
