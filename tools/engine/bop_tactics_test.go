package main

import "testing"

func TestAttackLearning(t *testing.T) {
	var m bopTactics
	for tick := int32(1); tick < 40; tick++ {
		m.observe(7, 100, tick, true, false, true)
	}
	if m.streak != 1 {
		t.Fatal("held move counted twice")
	}
	m.observe(7, 0, 40, false, false, false)
	m.observe(7, 100, 50, true, false, true)
	var w [6]float32
	m.adapt(51, &w)
	m.adapt(171, &w)
	if w != [6]float32{} {
		t.Fatal("reaction window ignored")
	}
	m.adapt(65, &w)
	if w[4] <= 0 || w[2] >= 0 || w[3] != 0 {
		t.Fatal("missing ranged response")
	}
	m.observe(7, 101, 70, true, true, false)
	if m.streak != 1 {
		t.Fatal("failed to forget")
	}
	m.observe(8, 101, 75, true, true, false)
	if m.streak != 1 {
		t.Fatal("leaked memory across opponents")
	}
}

func TestCounterplayIsBounded(t *testing.T) {
	for _, air := range []bool{true, false} {
		var m bopTactics
		for tick := int32(0); tick <= 200; tick += 20 {
			m.observe(1, 0, tick, false, false, false)
			m.observe(1, 200, tick+1, true, air, false)
		}
		var w [6]float32
		m.adapt(209, &w)
		if m.streak != 4 || w[3] <= 0 || (w[5] > 0) != air || (w[4] > 0) == air {
			t.Fatalf("unexpected response to air=%t: %v", air, w)
		}
		m.observe(1, 0, 480, false, false, false)
		m.observe(1, 200, 481, true, air, false)
		if m.streak != 1 {
			t.Fatal("stale attack history")
		}
	}
}

func TestBopOpportunity(t *testing.T) {
	var safe, threatened, full, punish [6]float32
	bopOpportunity(&safe, 150, 400, 3000, false, false)
	bopOpportunity(&threatened, 150, 400, 3000, true, false)
	bopOpportunity(&full, 150, 3000, 3000, false, false)
	bopOpportunity(&punish, 48, 2000, 3000, false, true)
	if safe[2] <= 0 || threatened[2] >= 0 || full[2] != 0 {
		t.Fatal("charge preference ignored distance, threat or meter")
	}
	if punish[1] <= punish[5] || punish[5] <= 0 || punish[2] >= 0 {
		t.Fatal("expected pressure during recovery")
	}
	if bopVariety(0, 0) <= bopVariety(1, 0) || bopVariety(1, 0) <= bopVariety(1, 1) || bopVariety(10, 4) != bopVariety(1000, 500) {
		t.Fatal("expected bounded recency penalty")
	}
}
