package application_test

import (
	"context"
	"errors"
	"testing"
	"time"

	"hobi/internal/adapters/memory"
	"hobi/internal/application"
	"hobi/internal/domain"
)

type generator func(context.Context, string, []string) (domain.Draft, error)

func (g generator) Generate(ctx context.Context, day string, h []string) (domain.Draft, error) {
	return g(ctx, day, h)
}

func TestExpiredReservationDoesNotOverwriteNewResult(t *testing.T) {
	now := time.Date(2026, 6, 1, 10, 0, 0, 0, time.UTC)
	input := domain.Request{Day: "2026-06-01", Interests: []string{"Cocina", "Fotografía", "Lectura"}}
	s := application.Daily{Store: &memory.Store{}, Now: func() time.Time { return now }}
	draft := domain.Draft{Hobby: "Lectura", Place: "En casa", Description: "Lee un poema", Steps: []string{"Abre", "Lee", "Fotografía"}, Minutes: 10}
	calls := 0
	s.AI = generator(func(ctx context.Context, day string, interests []string) (domain.Draft, error) {
		calls++
		result := draft
		if calls == 1 {
			now = now.Add(2 * time.Minute)
			if _, err := s.Execute(ctx, "user", input); err != nil {
				t.Fatal(err)
			}
			result.Title = "Antiguo"
		} else {
			result.Title = "Nuevo"
		}
		return result, nil
	})
	if _, err := s.Execute(t.Context(), "user", input); !errors.Is(err, application.ErrBusy) {
		t.Fatal(err)
	}
	if got, err := s.Execute(t.Context(), "user", input); err != nil || got.Title != "Nuevo" || calls != 2 {
		t.Fatalf("unexpected result %+v %v", got, err)
	}
}
