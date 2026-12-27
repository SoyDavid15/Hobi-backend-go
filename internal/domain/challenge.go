package domain

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"regexp"
	"slices"
	"strings"
	"time"
	"unicode/utf8"
)

var (
	ErrInvalid  = errors.New("invalid_request")
	ErrDay      = errors.New("invalid_day")
	ErrMismatch = errors.New("challenge_mismatch")
	ErrSwapped  = errors.New("already_swapped")
)
var hobbies = []string{"Fotografía", "Dibujo", "Cocina", "Deporte", "Música", "Lectura", "Jardinería", "Manualidades"}
var validID = regexp.MustCompile("^[A-Za-z0-9_-]{1,64}$")

type Request struct {
	Day        string   `json:"day"`
	Interests  []string `json:"interests"`
	Recent     []string `json:"recent"`
	PreviousID string   `json:"previousId,omitempty"`
}

func (r Request) Validate(now time.Time) error {
	if _, err := time.Parse(time.DateOnly, r.Day); err != nil {
		return ErrDay
	}
	// Only calendar dates currently possible between UTC-12 and UTC+14.
	now = now.UTC()
	if r.Day < now.Add(-12*time.Hour).Format(time.DateOnly) || r.Day > now.Add(14*time.Hour).Format(time.DateOnly) {
		return ErrDay
	}
	if len(r.Interests) < 3 || len(r.Interests) > len(hobbies) || len(r.Recent) > 100 {
		return ErrInvalid
	}
	for i, h := range r.Interests {
		if !slices.Contains(hobbies, h) || slices.Contains(r.Interests[:i], h) {
			return ErrInvalid
		}
	}
	for _, id := range r.Recent {
		if !validID.MatchString(id) {
			return ErrInvalid
		}
	}
	if r.PreviousID != "" && !validID.MatchString(r.PreviousID) {
		return ErrInvalid
	}
	return nil
}

type Draft struct {
	Hobby       string   `json:"hobby"`
	Title       string   `json:"title"`
	Description string   `json:"description"`
	Minutes     int      `json:"minutes"`
	Place       string   `json:"place"`
	Steps       []string `json:"steps"`
}

type Challenge struct {
	ID string `json:"id"`
	Draft
}

func validText(s string, max int) bool {
	return strings.TrimSpace(s) != "" && utf8.RuneCountInString(s) <= max
}

func (d Draft) Build(allowed, recent []string) (Challenge, error) {
	if !slices.Contains(allowed, d.Hobby) || d.Minutes < 5 || d.Minutes > 15 || len(d.Steps) != 3 ||
		!validText(d.Title, 80) || !validText(d.Description, 400) || !validText(d.Place, 80) {
		return Challenge{}, ErrInvalid
	}
	for _, step := range d.Steps {
		if !validText(step, 240) {
			return Challenge{}, ErrInvalid
		}
	}
	digest := sha256.Sum256([]byte(strings.ToLower(d.Hobby + ":" + strings.TrimSpace(d.Title))))
	id := hex.EncodeToString(digest[:12])
	if slices.Contains(recent, id) {
		return Challenge{}, ErrInvalid
	}
	return Challenge{ID: id, Draft: d}, nil
}

type Assignment struct {
	Challenge  Challenge
	ReplacedID string
}

// Resolve returns a cached result, including a replay of a successful swap.
func (a Assignment) Resolve(previous string) (Challenge, error) {
	if previous == "" || previous == a.ReplacedID {
		return a.Challenge, nil
	}
	if a.ReplacedID != "" {
		return Challenge{}, ErrSwapped
	}
	if previous != a.Challenge.ID {
		return Challenge{}, ErrMismatch
	}
	return Challenge{}, nil
}
