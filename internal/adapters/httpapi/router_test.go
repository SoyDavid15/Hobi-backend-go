package httpapi_test

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"hobi/internal/adapters/httpapi"
	"hobi/internal/adapters/memory"
	"hobi/internal/application"
	"hobi/internal/domain"
)

type generate func(context.Context, string, []string) (domain.Draft, error)

func (g generate) Generate(ctx context.Context, d string, h []string) (domain.Draft, error) {
	return g(ctx, d, h)
}

func sample(h string) domain.Draft {
	return domain.Draft{Hobby: h, Title: "Prueba", Minutes: 10, Place: "En casa", Description: "Descripción", Steps: []string{"Uno", "Dos", "Toma una foto"}}
}

func service(g application.Generator) application.Daily {
	return application.Daily{Store: &memory.Store{}, AI: g, Now: func() time.Time { return time.Date(2026, 2, 14, 8, 0, 0, 0, time.UTC) }}
}

func router(s application.Daily) http.Handler {
	return httpapi.Router(s, func(ctx context.Context, token string) (string, error) {
		if token == "user" || token == "other" {
			return token, nil
		}
		return "", errors.New("bad token")
	})
}

const payload = `{"day":"2026-02-14","interests":["Cocina","Música","Lectura"],"recent":[]}`

func post(t *testing.T, app http.Handler, user, path, body string, want int) string {
	t.Helper()
	req := httptest.NewRequest("POST", "/v1/challenges/"+path, strings.NewReader(body))
	req.Header.Set("Authorization", "Bearer "+user)
	req.Header.Set("Content-Type", "application/json")
	res := httptest.NewRecorder()
	app.ServeHTTP(res, req)
	if res.Code != want {
		t.Fatalf("HTTP %d, expected %d: %s", res.Code, want, res.Body.String())
	}
	return res.Body.String()
}

func TestValidation(t *testing.T) {
	app := router(service(nil))
	post(t, app, "bad", "daily", payload, 401)
	post(t, app, "user", "daily", payload, 503)
	for _, body := range []string{payload + "{}", strings.Replace(payload, "2026", "2027", 1), strings.Replace(payload, "Lectura", "Cocina", 1),
		strings.Replace(payload, "Lectura", "Otro", 1), strings.Replace(payload, "recent", "apiKey", 1)} {
		post(t, app, "user", "daily", body, 400)
	}
	post(t, app, "user", "swap", payload, 400)
}

func TestDailySwapAndCache(t *testing.T) {
	calls := 0
	app := router(service(generate(func(_ context.Context, _ string, h []string) (domain.Draft, error) {
		calls++
		return sample(h[0]), nil
	})))
	first := post(t, app, "user", "daily", payload, 200)
	if first != post(t, app, "user", "daily", payload, 200) {
		t.Fatal("cache miss")
	}
	swap := func(body string, status int) string {
		var ch domain.Challenge
		if err := json.Unmarshal([]byte(body), &ch); err != nil || ch.ID == "" {
			t.Fatal(body)
		}
		return post(t, app, "user", "swap", strings.TrimSuffix(payload, "}")+`,"previousId":"`+ch.ID+`"}`, status)
	}
	second := swap(first, 200)
	if first == second || swap(first, 200) != second || post(t, app, "user", "daily", payload, 200) != second {
		t.Fatal("bad swap replay")
	}
	swap(second, 409)
	post(t, app, "other", "daily", payload, 200)
	post(t, app, "user", "daily", strings.Replace(payload, "02-14", "02-13", 1), 200)
	if calls != 4 {
		t.Fatalf("got %d calls", calls)
	}
}

func TestLease(t *testing.T) {
	started := make(chan struct{})
	finish := make(chan struct{})
	s := service(generate(func(_ context.Context, _ string, h []string) (domain.Draft, error) {
		close(started)
		<-finish
		return sample(h[0]), nil
	}))
	var req domain.Request
	if err := json.Unmarshal([]byte(payload), &req); err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() { _, err := s.Execute(t.Context(), "user", req); done <- err }()
	<-started
	_, err := s.Execute(t.Context(), "user", req)
	close(finish)
	if !errors.Is(err, application.ErrBusy) {
		t.Fatal(err)
	}
	if err := <-done; err != nil {
		t.Fatal(err)
	}
}

func TestGenerationFailureAndRecovery(t *testing.T) {
	calls := 0
	app := router(service(generate(func(_ context.Context, _ string, h []string) (domain.Draft, error) {
		calls++
		switch calls {
		case 1:
			return domain.Draft{}, errors.New("secret")
		case 2:
			return sample("Fotografía"), nil
		case 3:
			d := sample("Cocina")
			d.Steps = d.Steps[:2]
			return d, nil
		default:
			return sample(h[0]), nil
		}
	})))
	for range 3 {
		if body := post(t, app, "user", "daily", payload, 502); strings.Contains(body, "secret") {
			t.Fatal("leak")
		}
	}
	post(t, app, "user", "daily", payload, 200)
}

func TestLimitPerUser(t *testing.T) {
	app := router(service(nil))
	for range 20 {
		post(t, app, "user", "daily", payload, 503)
	}
	post(t, app, "user", "daily", payload, 429)
	post(t, app, "other", "daily", payload, 503)
}
