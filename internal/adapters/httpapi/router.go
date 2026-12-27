package httpapi

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"
	"strings"
	"sync"
	"time"

	"hobi/internal/application"
	"hobi/internal/domain"
)

type Authenticate func(context.Context, string) (string, error)

func reply(w http.ResponseWriter, status int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(body)
}

func fail(w http.ResponseWriter, status int, code string) {
	reply(w, status, map[string]string{"error": code})
}

func Router(service application.Daily, auth Authenticate) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, r *http.Request) {
		reply(w, 200, map[string]string{"status": "ok"})
	})

	var mu sync.Mutex
	var minute int64
	var counts map[string]int
	allow := func(user string) bool {
		mu.Lock()
		defer mu.Unlock()
		current := time.Now().Unix() / 60
		if current != minute || counts == nil {
			counts = map[string]int{}
			minute = current
		}
		counts[user]++
		return counts[user] <= 20
	}

	handle := func(swap bool) http.HandlerFunc {
		return func(w http.ResponseWriter, r *http.Request) {
			header := strings.Fields(r.Header.Get("Authorization"))
			if len(header) != 2 || !strings.EqualFold(header[0], "Bearer") {
				fail(w, 401, "unauthorized")
				return
			}
			user, err := auth(r.Context(), header[1])
			if err != nil || user == "" {
				fail(w, 401, "unauthorized")
				return
			}
			if !allow(user) {
				fail(w, 429, "rate_limited")
				return
			}
			typ, _, _ := mime.ParseMediaType(r.Header.Get("Content-Type"))
			if typ != "application/json" {
				fail(w, 415, "invalid_request")
				return
			}
			dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 16384))
			dec.DisallowUnknownFields()
			var input domain.Request
			if dec.Decode(&input) != nil || dec.Decode(new(any)) != io.EOF || swap != (input.PreviousID != "") {
				fail(w, 400, "invalid_request")
				return
			}
			challenge, err := service.Execute(r.Context(), user, input)
			switch {
			case err == nil:
				reply(w, 200, challenge)
			case errors.Is(err, domain.ErrInvalid):
				fail(w, 400, "invalid_request")
			case errors.Is(err, domain.ErrDay):
				fail(w, 400, "invalid_day")
			case errors.Is(err, domain.ErrMismatch):
				fail(w, 409, "challenge_mismatch")
			case errors.Is(err, domain.ErrSwapped):
				fail(w, 409, "already_swapped")
			case errors.Is(err, application.ErrBusy):
				w.Header().Set("Retry-After", "2")
				fail(w, 409, "in_progress")
			case errors.Is(err, application.ErrGeneration):
				fail(w, 502, "generation_failed")
			case errors.Is(err, application.ErrUnconfigured):
				fail(w, 503, "unconfigured")
			default:
				fail(w, 500, "internal_error")
			}
		}
	}
	mux.HandleFunc("POST /v1/challenges/daily", handle(false))
	mux.HandleFunc("POST /v1/challenges/swap", handle(true))
	return mux
}
