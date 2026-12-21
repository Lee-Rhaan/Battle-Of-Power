package main

// Short, decelerating movement in spectator duels. No state changes,
// invulnerability, damage edits or changes to a fighter's native velocity.
type bopImpulse struct {
	kind                                           string
	left, rest, rushRest, breaks, repels, pursuits int32
	direction                                      float32
}

func bopOnFloor(c *Char) bool {
	return c.bindTime == 0 && !c.csf(CSF_posfreeze) && c.localscl > 0 && c.ss.sb.playerNo == c.playerNo &&
		(c.ss.stateType == ST_S || c.ss.stateType == ST_C) && Abs(c.pos[1]) < 3 &&
		!c.asf(ASF_invisible) && c.csf(CSF_screenbound) && c.csf(CSF_stagebound)
}

func bopContactKind(c *Char) bool {
	return c.ghv.attr&int32(AT_NA|AT_SA) != 0 && c.ghv.attr&int32(AT_AT|AT_HA) == 0 &&
		!c.ghv.fallflag && c.ss.moveType == MT_H
}

func (d *bopDuel) relief(c *Char, t int32) (string, int32) {
	if sys.maxPowerMode || d.stagger.rest > t || d.gap > 58 || !bopContactKind(c) || c.ss.time < 1 {
		return "", 0
	}
	if c.inGuardState() && d.guardRun >= 2 && t-d.lastGuard < 14 && c.getPower() >= 250 {
		return "pushBlock", 250
	}
	if c.ss.no >= 5000 && c.ss.no <= 5019 && d.hitRun >= 4 && t-d.lastWound < 12 && c.getPower() >= 500 {
		return "breakAway", 500
	}
	return "", 0
}

func (d *bopDuel) canPursue(c, e *Char, charging bool, t int32) bool {
	return d.stagger.rushRest <= t && d.intent == bopPunish && !d.incoming && d.gap >= 53 && d.gap <= 168 &&
		e.ss.moveType == MT_I && c.ctrl() && c.ss.stateType == ST_S && !c.inGuardState() && c.ss.moveType == MT_I &&
		(charging || t <= d.punishUntil) && c.distX(e, c)*c.facing > 0
}

func (d *bopDuel) start(c, e *Char, p *bopStrategy, t int32) {
	if e.ss.moveType == MT_H || c.pos[0]*c.localscl == e.pos[0]*e.localscl {
		return
	}
	v := &d.stagger
	kind, cost := d.relief(c, t)
	switch kind {
	case "pushBlock":
		v.repels++
	case "breakAway":
		v.breaks++
	default:
		if !d.canPursue(c, e, p.exchange.charging, t) {
			return
		}
		kind = "pursuit"
		v.pursuits++
	}
	if cost > 0 {
		c.powerAdd(-cost)
		v.rest = t + 210
		d.guardRun, d.hitRun = 0, 0
	}
	v.rushRest = t + 100
	v.kind, v.left, v.direction = kind, 6, 1
	if c.pos[0]*c.localscl > e.pos[0]*e.localscl {
		v.direction = -1
	}
	bop29Event(kind, c.gi().displayname, c.teamside+1, cost)
}

func bopSlide(c *Char, delta float32) {
	c.setPosX(c.pos[0]+delta/c.localscl, false)
	c.xScreenBound()
}

func (v *bopImpulse) step(c, e *Char) {
	if v.left <= 0 {
		return
	}
	travel := float32(v.left) * c.localscl
	v.left--
	offset := (e.pos[0]*e.localscl - c.pos[0]*c.localscl) * v.direction
	if offset <= 0 || e.ss.moveType == MT_H || v.kind != "pursuit" && c.ss.moveType == MT_A {
		v.left = 0
		return
	}
	if v.kind == "pursuit" {
		room := offset - c.sizeWidth[0]*c.localscl - e.sizeWidth[0]*e.localscl - 12*c.localscl
		if room <= 0 || !c.ctrl() || c.ss.moveType != MT_I || c.inGuardState() || e.ss.moveType != MT_I {
			v.left = 0
			return
		}
		bopSlide(c, v.direction*min(room, travel*2))
		return
	}
	// Divide the recoil between both fighters. Transfer unused space at
	// the wall to the attacker. A second hit still follows native rules.
	space := c.backEdgeBodyDist()
	if c.facing != v.direction {
		space = c.frontEdgeBodyDist()
	}
	back := min(travel, max(float32(0), space*c.localscl))
	bopSlide(c, -v.direction*back)
	bopSlide(e, v.direction*(travel*2.6-back))
}

func bopMovementAllowed(c *Char) bool {
	kind := bop29Kind(c)
	return !c.csf(CSF_gethit) && bopOnFloor(c) && kind != "form" && kind != "super" && c.alive() && c.getAILevel() > 0
}

// Run after both plans sample the same collision result, once per tick.
// Inactive, human, partner, borrowed and paused states cannot spend meter.
func bopResolveDuels(s *System) {
	if s.supertime > 0 || s.pausetime > 0 || len(s.chars[0]) == 0 || len(s.chars[1]) == 0 {
		return
	}
	a, b := s.chars[0][0], s.chars[1][0]
	if a == nil || b == nil || a.hitPause() || b.hitPause() || a.pauseBool || b.pauseBool {
		return
	}
	if a.numPartner() != 0 || b.numPartner() != 0 || !a.activelyFighting() || !b.activelyFighting() {
		return
	}
	if !bopMovementAllowed(a) || !bopMovementAllowed(b) || bopCPUPlan(a) == nil || bopCPUPlan(b) == nil {
		bop29Memo[0].plan.duel.stagger.left = 0
		bop29Memo[1].plan.duel.stagger.left = 0
		return
	}
	for i, c := range [2]*Char{a, b} {
		p := &bop29Memo[i].plan
		d := &p.duel
		e := s.chars[1-i][0]
		if d.stagger.left == 0 {
			d.start(c, e, p, p.exchange.clock)
		}
		d.stagger.step(c, e)
	}
}
