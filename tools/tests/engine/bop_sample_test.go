//go:build js && wasm

package main

import "fmt"

// Read collision and control outcomes every frame. AT output alone omits
// contacts that occur between state changes and periodic samples.
type duelMeasurement struct {
	state, form, gap, height, start, startup, lastBox, contact, cost, damage int32
	lastPower, lastLife, prior, priorAt, follow, breaks, breakHP, breakTick  int32
	air, hit, guard, pending, attacking                                      bool
}

func (m *duelMeasurement) defense(c *Char, tick int32, count int32, side int) {
	if count > m.breaks {
		m.pending, m.breakHP, m.breakTick = true, c.life, tick
	}
	m.breaks = count
	if m.pending && (c.life < m.breakHP || c.ctrl()) {
		fmt.Println("ESCAPE", side, m.breakTick, tick, c.life >= m.breakHP)
		m.pending = false
	}
}

func (m *duelMeasurement) observe(c, e *Char, side int, tick int32) {
	p := &bop29Memo[side].plan
	m.defense(c, tick, p.duel.stagger.breaks, side)
	own := c.ss.sb.playerNo == side
	attack := own && c.ss.moveType == MT_A
	clock := p.exchange.clock
	if m.state != 0 && (!own || c.ss.moveType == MT_H || (!attack && c.ctrl()) || clock-m.start > 480) {
		m.finish(side, clock, !own || c.ss.moveType == MT_H)
	}
	if attack && !m.attacking && m.state == 0 {
		m.start, m.state, m.form = clock, c.ss.no, p.form
		m.gap, m.height = int32(Abs(c.distX(e, c))), int32(c.distY(e, c))
		m.air = e.ss.stateType == ST_A
		if clock-m.priorAt <= 12 && e.ss.moveType == MT_H && !e.inGuardState() {
			m.follow = m.prior
		}
	}
	if m.state != 0 {
		m.record(c, e, clock-m.start+1)
	}
	m.lastLife, m.lastPower, m.attacking = e.life, c.getPower(), attack
}

func (m *duelMeasurement) record(c, e *Char, age int32) {
	m.cost += max(0, m.lastPower-c.getPower())
	m.damage += max(0, m.lastLife-e.life)
	if c.ss.moveType != MT_A {
		return
	}
	if len(c.getClsn(1)) > 0 {
		if m.startup == 0 {
			m.startup = age
		}
		m.lastBox = age
	}
	m.hit = m.hit || c.moveHit() > 0
	m.guard = m.guard || c.moveGuarded() > 0
	if m.contact == 0 && (m.hit || m.guard) {
		m.contact = age
	}
}

func (m *duelMeasurement) finish(side int, t int32, interrupted bool) {
	fmt.Println("MOVE11", side, m.form, m.state, m.gap, m.height, Btoi(m.air), m.startup, m.lastBox, m.contact, t-m.start,
		Btoi(m.hit), Btoi(m.guard), Btoi(interrupted), m.damage, m.cost, m.follow)
	m.prior, m.priorAt = 0, t
	if m.hit && !interrupted {
		m.prior = m.state
	}
	m.state, m.contact, m.lastBox, m.startup, m.cost, m.damage, m.follow = 0, 0, 0, 0, 0, 0, 0
	m.hit, m.guard = false, false
}
