package domain

import (
	"errors"
	"testing"
	"time"
)

func TestCalendarBoundaries(t *testing.T) {
	now := time.Date(2026, 1, 1, 10, 30, 0, 0, time.UTC)
	req := Request{Interests: []string{"Cocina", "Jardinería", "Música"}}
	for _, day := range []string{"2025-12-31", "2026-01-01", "2026-01-02"} {
		req.Day = day
		if err := req.Validate(now); err != nil {
			t.Errorf("rejected possible local date %s", day)
		}
	}
	for _, day := range []string{"2026-02-30", "2025-12-30", "2026-01-03", "malformed"} {
		req.Day = day
		if !errors.Is(req.Validate(now), ErrDay) {
			t.Errorf("accepted impossible local date %s", day)
		}
	}
}

func TestRecentChallenges(t *testing.T) {
	draft := Draft{Hobby: "Cocina", Title: "Ensalada", Description: "Combina tres colores", Minutes: 5, Place: "Casa", Steps: []string{"Elige", "Combina", "Haz una foto"}}
	allowed := []string{"Cocina"}
	first, err := draft.Build(allowed, nil)
	if err != nil {
		t.Fatal(err)
	}
	draft.Title = "  ENSALADA "
	if _, err := draft.Build(allowed, []string{first.ID}); !errors.Is(err, ErrInvalid) {
		t.Fatal("accepted a repeated challenge")
	}
	draft.Minutes = 16
	if _, err := draft.Build(allowed, nil); !errors.Is(err, ErrInvalid) {
		t.Fatal("duration not enforced")
	}
}
