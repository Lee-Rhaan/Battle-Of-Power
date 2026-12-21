package main

// The CPU can enter a move through native -3/-2/-1 commands, including
// computed destinations which cannot be enumerated by the script compiler.
// Remember only accepted neutral starts. Internal chains and multi-hit
// transitions run in the move's own state and never spend another turn.
type bopExchange struct {
	starts                                   [4]bopStart
	clock, pressure, response, quiet, threat int32
	distance                                 float32
	charging, vulnerable, retreat            bool
}

type bopStart struct {
	state, tick int32
}

func (x *bopExchange) remember(n int32) {
	copy(x.starts[1:], x.starts[:len(x.starts)-1])
	x.starts[0] = bopStart{n, x.clock}
}

// After a sustained juggle, allow an actual wake-up. Hit pause and the
// knockdown itself must not use up the defender's response frames.
func (x *bopExchange) tempo(locked, ready, attacking bool) {
	x.clock++
	if attacking {
		x.pressure, x.response = 0, 0
		return
	}
	if locked {
		x.pressure = min(120, x.pressure+1)
		if x.pressure >= 70 {
			x.response = 22
		}
	} else if ready {
		x.pressure = max(0, x.pressure-12)
		x.response = max(0, x.response-1)
	} else {
		x.response = max(0, x.response-1)
	}
}

func (x *bopExchange) sample(c, e *Char) {
	locked := e.ss.moveType == MT_H || e.ss.stateType == ST_L
	x.tempo(locked, e.ctrl(), e.ss.moveType == MT_A || c.ss.moveType == MT_H)
	x.distance = Abs(c.distX(e, c))
	x.charging = bop29Kind(e) == "charge"
	x.vulnerable = e.ss.moveType == MT_I && !e.ctrl() && !locked && !e.inGuardState()
	x.retreat = c.backEdgeBodyDist() > 45
	if c.ctrl() && c.ss.moveType == MT_I && !c.inGuardState() {
		x.quiet = min(120, x.quiet+1)
	} else {
		x.quiet = 0
	}
	if e.ss.moveType == MT_A && (x.distance < 105 || c.inguarddist) {
		x.threat = min(120, x.threat+1)
	} else {
		x.threat = 0
	}
}

func (x *bopExchange) repeat(n int32) bool {
	last := x.starts[0]
	if last.state == n && x.clock-last.tick < 36 {
		return true
	}
	var count int
	for _, a := range x.starts {
		if a.state == n && x.clock-a.tick < 210 {
			count++
		}
	}
	return count >= 2 && x.clock-last.tick < 60
}

// Only affect local AI roots in active play. The same code runs for the
// two sides, and every timer is in gameplay ticks rather than wall time.
func bopCPUPlan(c *Char) *bopStrategy {
	if c.helperIndex != 0 || c.controller >= 0 || c.ss.sb.playerNo != c.playerNo ||
		c.life <= 0 || sys.roundState() != 2 || c.mapArray["bop33_safe"] != 0 {
		return nil
	}
	m := &bop29Memo[c.playerNo]
	if m.id != c.id || m.plan.moves == nil || m.plan.lastTick != sys.matchTime {
		return nil
	}
	return &m.plan
}

func (p *bopStrategy) shouldWait(n int32) bool {
	x := &p.exchange
	if x.response > 0 || x.repeat(n) || p.duel.opening.recovering(n, x.clock) {
		return true
	}
	// A failed, direct close attack shouldn't outrank walking into range.
	// A change in distance, or the opponent moving in, reopens the option.
	if x.distance < 70 || x.threat > 0 || x.quiet > 36 {
		return false
	}
	for _, a := range p.history {
		if a.state == n && a.missed && a.band == p.band && p.lastTick-a.end < 220 {
			return true
		}
	}
	return false
}

// The Shukaku stance has its own neutral controls in -3. Its standing,
// forward and backward states deliberately leave the engine Ctrl flag off.
// Do not relax the control check for other form states or internal chains.
func bopShukakuNeutral(c *Char) bool {
	switch c.ss.no {
	case 3401, 3420, 3421:
		return bop30Key(c) == "gaara_g6" && c.ss.moveType == MT_I
	}
	return false
}

// Called after the controller has evaluated its exact destination, before
// any animation, ctrl or state changes. Returning false to the interpreter
// lets the next legal command compete in the same pass.
func bopDeferOpener(c *Char, n int32) bool {
	if c.minus < -3 || c.minus > -1 || n <= 0 {
		return false
	}
	p := bopCPUPlan(c)
	if p == nil {
		return false
	}
	// Some packs dispatch an independent technique from a negative
	// controller while the previous normal is still in startup. Ctrl and
	// neutral-only rest gates do not cover this input path.
	if p.finisher.deferCancel(c, n, p.exchange.clock) {
		return true
	}
	if c.ss.moveType != MT_I {
		return false
	}
	kind := bop29Profile(c.gi().def, n)
	if kind == "" && p.repeatedWindup(c, n) {
		return true
	}
	attack := p.moves[n].id != 0 || (n >= 200 && kind == "" && c.gi().states[n].moveType == MT_A)
	if !attack && kind == "" {
		return false
	}
	// A later negative controller can otherwise replace the first choice
	// before its StateDef runs (and before it pays meter).
	return p.deferChoice(c, kind, n, attack)
}

func (p *bopStrategy) deferChoice(c *Char, kind string, n int32, attack bool) bool {
	if c.stchtmp && p.commitTick == sys.matchTime && p.committed == c.ss.no {
		return true
	}
	if !c.ctrl() {
		// Native dash cancels can restart pressure before the opponent stands.
		dash := c.ss.no >= 100 && c.ss.no <= 110 || c.ss.no == 60 || c.ss.no == 21
		return attack && (dash || bopShukakuNeutral(c)) && (p.exchange.response > 0 || p.duel.opening.recovering(n, p.exchange.clock))
	}
	if p.duel.hold(p, kind, n, attack) || p.reconsider(n, kind) {
		return true
	}
	if kind == "charge" && (p.exchange.threat > 0 || p.exchange.distance < 65) {
		return true
	}
	if attack && kind != "counter" && kind != "form" && kind != "mobility" {
		if p.shouldWait(n) {
			return true
		}
		p.exchange.remember(n)
	}
	p.committed, p.commitTick = n, sys.matchTime
	return false
}

// Only replace the randomly held direction. Button inputs, player commands,
// charge releases, air control and the fighter's own AI are left intact.
func bopFootwork(c *Char, buttons *[14]bool) {
	if (!c.ctrl() || c.ss.moveType != MT_I) && !c.inGuardState() || (c.ss.stateType != ST_S && c.ss.stateType != ST_C) ||
		c.hitPause() || c.pauseBool {
		return
	}
	p := bopCPUPlan(c)
	if p == nil {
		return
	}
	dir := p.footworkDirection(c)
	if dir == 0 {
		return
	}
	right := c.facing*float32(dir) > 0
	buttons[0], buttons[1], buttons[2], buttons[3] = false, p.duel.intent == bopCover && p.duel.guardLow, !right, right
}

func (p *bopStrategy) footworkDirection(c *Char) int {
	if p.duel.intent != bopNeutral && (!c.inGuardState() || p.duel.intent == bopCover) {
		if dir := p.duel.direction(); dir != 0 {
			return dir
		}
	}
	if c.inGuardState() || c.ss.stateType != ST_S {
		return 0
	}
	x := &p.exchange
	return x.direction(p.mix(17, x.clock))
}

func (x *bopExchange) direction(roll int32) int {
	switch {
	case x.response > 0 && x.retreat:
		return -1
	case x.threat >= 5 && x.threat <= 24 && roll < 66:
		return -1
	case x.distance > 52 && (x.charging || x.vulnerable || x.quiet >= 16):
		return 1
	case x.distance > 115 && roll < 84:
		return 1
	case x.distance < 38 && x.retreat && x.quiet >= 6 && roll < 24:
		return -1
	}
	return 0
}

// Keep the most recent substantial technique across normal attacks, helper
// spawns and opponent turns. An intervening technique rotates the choice.
type bopFinisher struct {
	state, last, run int32
	active           bool
}

func (f *bopFinisher) observe(n int32, kind string, t int32) {
	if kind != "super" && (kind != "special" || n < 1000) {
		f.active = false
		return
	}
	if !f.active || f.state != n {
		f.run = bopSequence(n == f.state && t-f.last < 720, f.run)
	}
	f.active, f.state, f.last = true, n, t
}

func (f *bopFinisher) deferCancel(c *Char, n, t int32) bool {
	// The walk takes 1000 on entry. Its two AI commands check 500 and
	// omit Ctrl, so they can continually drain a half bar during a string.
	walk := n == 33200 && bop30Key(c) == "whitebeard"
	if walk && (c.getPower() < 1000 || c.ss.moveType == MT_H) {
		return true
	}
	if f.state != n || f.active {
		return false
	}
	if walk {
		return t-f.last < 600
	}
	// Keep real hit confirms and guard cancels. The normal script still
	// decides if, when and how an alternative move can start.
	if c.ss.moveType != MT_A || c.moveContact() != 0 {
		return false
	}
	return t-f.last < min(540, 180*f.run)
}
