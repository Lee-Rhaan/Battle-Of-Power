//go:build js && wasm

package main

import (
	"sort"
	"testing"
)

// A neutral decision matrix for installed scripts. No textures, sound, hit
// simulation or forced state changes on the opponent. In particular, a move
// gated by an intro helper need not appear in this test.
func TestMatchDecisionSweep(t *testing.T) {
	keys := make([]string, 0, len(bopMoves))
	for key := range bopMoves {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	if len(keys) < 203 {
		t.Fatal("incomplete combat roster", len(keys))
	}
	seed, sequence := sys.randseed, bop30Sequence
	defer func() { sys.randseed, bop30Sequence = seed, sequence }()
	for _, key := range keys {
		t.Run(key, func(t *testing.T) {
			c, e := matchScript(t, key)
			c.setAILevel(8)
			defer c.setAILevel(0)
			c.localcoord, e.localcoord = 320, 320
			c.mapArray, e.mapArray = make(map[string]float32), make(map[string]float32)
			c.gi().palettedata = newPaldata()
			sys.gameWidth, sys.gameHeight, sys.preMatchTime = 320, 240, 0
			Srand(8328)
			bop30Sequence = 23412
			m := bop29Memory{state: -999, life: c.life}
			choices := make(map[int32]int)
			for i := int32(0); i < 240; i++ {
				decisionScene(c, e, i)
				sys.matchTime = 12 + i*36
				bop30Tick(c, &m, sys.matchTime)
				m.state = 0
				c.minus = -2
				sb := c.gi().states[-2]
				if !sb.run(c) {
					continue
				}
				if _, ok := c.gi().states[c.ss.no]; !ok {
					t.Fatalf("scenario %d selected missing state %d", i, c.ss.no)
				}
				choices[c.ss.no]++
				c.ss.moveType = MT_A
				c.setCtrl(false)
				sys.matchTime += 26
				bop30Tick(c, &m, sys.matchTime)
				m.state = c.ss.no
			}
			t.Logf("eligible %d, selected %v", len(m.bop40Eligible), choices)
		})
	}
}

func decisionScene(c, e *Char, i int32) {
	c.ss.no, c.ss.time, c.ss.stateType, c.ss.moveType = 0, 16, ST_S, MT_I
	c.ss.sb = c.gi().states[0]
	c.ss.sb.playerNo = c.playerNo
	c.setCtrl(true)
	c.facing, c.stchtmp = 1, false
	c.power = [...]int32{0, 900, 2000, 3000, 3000}[i%5]
	c.life = 4000 - (i/60)*1150
	e.setCtrl(i%6 != 4)
	e.ss.moveType, e.ss.stateType = MT_I, ST_S
	switch i % 6 {
	case 1:
		e.ss.stateType = ST_A
	case 2:
		e.ss.moveType = MT_A
	case 3:
		e.ss.moveType = MT_H
	}
	e.pos[0] = [...]float32{15, 36, 70, 120, 190, 265, 40}[i%7]
	e.interPos = e.pos
}

// Exercise further stages of transformations with the prerequisite state
// already established. This checks the real eligibility and choice logic,
// independently of whether an opponent allows an entire chain in one round.
type formScenario struct {
	state, variable, value int32
}

func TestMatchConditionalForms(t *testing.T) {
	samples := map[string][]formScenario{
		"ben_master_control":       {{1001, 2, 1}, {2001, 3, 1}, {9800, 8, 1}, {13001, 11, 1}},
		"ben_ultimate_alien":       {{300, 53, 1000}, {985, 2, 0}, {1700, 2, 1}, {2700, 2, 2}, {3700, 2, 3}, {4700, 2, 4}, {12700, 2, 6}, {16700, 2, 8}, {34700, 2, 17}},
		"broly":                    {{800, 4, 1}},
		"gogeta":                   {{802, 2, 1}, {806, 2, 3}, {812, 2, 6}, {31300, 2, 4}, {31700, 2, 4}, {37700, 2, 7}},
		"gohan":                    {{800, 2, 1}, {1900, 2, 2}},
		"goku_dbs":                 {{1906, 2, 6}},
		"goku_gt_rafamugen":        {{800, 2, 1}, {900, 2, 2}},
		"ichigo":                   {{2800, 2, 1}, {15800, 2, 4}},
		"ichigo_fullbring_kamisei": {{910, 2, 2}},
		"kenpachi":                 {{4700, 2, 2}, {4710, 2, 1}},
		"kratos":                   {{161500, 12, 3}},
		"madara_all_forms":         {{900, 2, 2}, {46000, 2, 1}},
		"mihawk":                   {{99671, 2, 0}},
		"naruto":                   {{900, 2, 2}, {1600, 2, 6}, {1700, 2, 5}, {33001, 2, 3}, {40001, 2, 4}},
		"obito":                    {{3600, 2, 1}},
		"obito_blood_night":        {{880, 5, 0}},
		"raikage_ay":               {{2190, 3, 300}},
		"rayleigh":                 {{99671, 2, 0}},
		"rock_lee":                 {{2190, 3, 500}},
		"toshiro":                  {{190000, 2, 1}},
		"urahara_shikai_bankai":    {{910, 2, 2}},
		"vegeta":                   {{1800, 2, 0}},
		"vegito":                   {{12800, 2, 1}},
		"yhwach_joey":              {{11300, 11, 10000}},
		"zangetsu_kuro_v2":         {{900, 2, 2}},
	}

	for key, scenes := range samples {
		t.Run(key, func(t *testing.T) {
			c, e := matchScript(t, key)
			c.localcoord, e.localcoord = 320, 320
			c.setAILevel(8)
			defer c.setAILevel(0)
			sys.gameWidth, sys.gameHeight, sys.preMatchTime = 320, 240, 0
			c.gi().palettedata = newPaldata()
			for _, scene := range scenes {
				checkFormChoice(t, key, c, e, scene)
			}
		})
	}
}

func (s formScenario) prepare(key string, c *Char) {
	c.life = 250
	switch key {
	case "gogeta":
		c.powerMax = 12000
	case "vegeta":
		sys.round = 2
	case "obito_blood_night":
		c.ss.stateType = ST_C
	case "mihawk", "rayleigh":
		c.fvarSet(39, 84)
	case "ben_ultimate_alien":
		c.fvarSet(34, 100)
		c.varSet(53, 1000)
	case "ben_master_control":
		for j := int32(2); j < 14; j++ {
			c.varSet(j, 0)
		}
	}
	c.power = c.powerMax
	c.varSet(s.variable, s.value)
}

func checkFormChoice(t *testing.T, key string, c, e *Char, s formScenario) {
	t.Helper()
	c.mapArray, e.mapArray = make(map[string]float32), make(map[string]float32)
	Srand(8328)
	bop30Sequence = 23412
	m := bop29Memory{state: -999, life: c.life}
	sb := c.gi().states[-2]
	for i := int32(0); i < 180; i++ {
		decisionScene(c, e, i)
		s.prepare(key, c)
		sys.matchTime = 12 + i*36
		bop30Tick(c, &m, sys.matchTime)
		m.state = 0
		c.minus = -2
		if !sb.run(c) {
			continue
		}
		if c.ss.no == s.state {
			return
		}
		c.setCtrl(false)
		sys.matchTime += 26
		bop30Tick(c, &m, sys.matchTime)
		m.state = c.ss.no
	}
	t.Errorf("never selected form %d, last eligible tick %v", s.state, c.mapArray[bop33Routes[key][s.state].eligible])
}
