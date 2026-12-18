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
