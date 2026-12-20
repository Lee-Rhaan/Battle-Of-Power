package main

// Record attack openings, not individual hits of a multi-hit move.
// Reactions last at most two seconds and fade when the pattern changes.
type bopTactics struct {
	opponent, state, last, streak int32
	attacking, airborne, distant  bool
}

func (m *bopTactics) observe(id, state, tick int32, attacking, airborne, distant bool) {
	if m.opponent != id || tick < m.last {
		*m = bopTactics{opponent: id}
	}
	entered := attacking && (!m.attacking || state != m.state)
	m.attacking = attacking
	if !entered {
		return
	}
	repeat := state == m.state && tick-m.last <= 240
	m.state, m.last = state, tick
	m.airborne, m.distant = airborne, distant
	if repeat && m.streak < 4 {
		m.streak++
	} else if !repeat {
		m.streak = 1
	}
}

func (m *bopTactics) adapt(tick int32, weights *[6]float32) {
	age := tick - m.last
	if m.streak < 2 || age < 8 || age >= 120 {
		return
	}
	strength := float32(m.streak-1) * float32(120-age) / 112
	weights[2] -= 10 * strength // avoid vulnerable charging
	switch {
	case m.airborne:
		weights[3] += 12 * strength // counter the approach
		weights[5] += 6 * strength
	case m.distant:
		weights[4] += 15 * strength // close the gap
	default:
		weights[3] += 9 * strength
		weights[4] += 7 * strength
	}
}

// Scores influence only the choice between already legal commands.
func bopOpportunity(w *[6]float32, gap float32, power, capacity int32, threatened, opening bool) {
	if threatened {
		w[2] -= 160
		return
	}
	if opening && gap < 135 {
		w[1] += 145
		w[5] += 75
		w[2] -= 100
	} else if capacity > 0 && power < capacity/2 && gap >= 115 {
		w[2] += 165
	}
}

func bopVariety(uses, recent int32) int32 {
	if uses == 0 && recent == 0 {
		return 95
	}
	return -min(recent, 4)*65 - min(uses, 6)*12
}
