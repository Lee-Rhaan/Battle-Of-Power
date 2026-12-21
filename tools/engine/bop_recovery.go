package main

// Shared by humans and CPUs. Counts active simulation ticks, never render frames.
type bopRecoveryClock struct {
	outside, captured, abandoned int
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
	return w.outside >= limit || w.abandoned >= 120 || w.captured >= 720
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
