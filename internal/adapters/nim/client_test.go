package nim

import (
	"io"
	"net/http"
	"strings"
	"testing"
)

type roundTrip func(*http.Request) (*http.Response, error)

func (f roundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestNIM(t *testing.T) {
	c := New([]string{"old", "new"}, "example")
	calls := 0
	c.http.Transport = roundTrip(func(r *http.Request) (*http.Response, error) {
		calls++
		body, _ := io.ReadAll(r.Body)
		if r.URL.String() != endpoint || !strings.Contains(string(body), `"model":"example"`) || strings.Contains(string(body), "Bearer") {
			t.Fatal("unexpected request")
		}
		status := 200
		if r.Header.Get("Authorization") == "Bearer old" {
			status = 401
		} else if r.Header.Get("Authorization") != "Bearer new" {
			t.Fatal("wrong key")
		}
		return &http.Response{StatusCode: status, Body: io.NopCloser(strings.NewReader(`{"choices":[{"message":{"content":"{\"hobby\":\"Cocina\"}"}}]}`))}, nil
	})
	for range 2 {
		d, err := c.Generate(t.Context(), "2026-02-14", []string{"Cocina"})
		if err != nil || d.Hobby != "Cocina" {
			t.Fatalf("%+v %v", d, err)
		}
	}
	if calls != 3 {
		t.Fatalf("expected 3 calls, got %d", calls)
	}
}

func TestQuota(t *testing.T) {
	c := New([]string{"one", "two"}, "example")
	calls := 0
	c.http.Transport = roundTrip(func(r *http.Request) (*http.Response, error) {
		calls++
		return &http.Response{StatusCode: 429, Body: io.NopCloser(strings.NewReader("secret"))}, nil
	})
	_, err := c.Generate(t.Context(), "2026-02-14", nil)
	if err == nil || strings.Contains(err.Error(), "secret") || calls != 1 {
		t.Fatal("quota handling")
	}
}
