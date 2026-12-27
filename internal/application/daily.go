package application

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"errors"
	"fmt"
	"time"

	"hobi/internal/domain"
)

var (
	ErrBusy         = errors.New("in_progress")
	ErrGeneration   = errors.New("generation_failed")
	ErrUnconfigured = errors.New("unconfigured")
)

type Generator interface {
	Generate(ctx context.Context, day string, interests []string) (domain.Draft, error)
}

type State struct {
	Assignment domain.Assignment
	Lease      string
	Until      time.Time
}

// Update atomically applies a change. A store may replay the callback on conflict.
// Returning false skips the write.
type Repository interface {
	Update(ctx context.Context, key string, change func(*State) (bool, error)) error
}

type Daily struct {
	Store Repository
	AI    Generator
	Now   func() time.Time
}

func (s Daily) Execute(ctx context.Context, user string, r domain.Request) (domain.Challenge, error) {
	if err := r.Validate(s.Now()); err != nil {
		return domain.Challenge{}, err
	}
	key := fmt.Sprintf("%x", sha256.Sum256([]byte(user+"\x00"+r.Day)))
	lease := rand.Text()
	var cached domain.Challenge
	var previousHobby string
	err := s.Store.Update(ctx, key, func(st *State) (bool, error) {
		result, err := st.Assignment.Resolve(r.PreviousID)
		cached = result
		if err != nil || cached.ID != "" {
			return false, err
		}
		if s.AI == nil {
			return false, ErrUnconfigured
		}
		now := s.Now()
		if st.Until.After(now) {
			return false, ErrBusy
		}
		previousHobby = st.Assignment.Challenge.Hobby
		st.Lease, st.Until = lease, now.Add(time.Minute)
		return true, nil
	})
	if err != nil || cached.ID != "" {
		return cached, err
	}

	// Call the paid provider outside the retriable transaction.
	allowed := make([]string, 0, len(r.Interests))
	for _, h := range r.Interests {
		if h != previousHobby {
			allowed = append(allowed, h)
		}
	}
	generateCtx, cancel := context.WithTimeout(ctx, 25*time.Second)
	defer cancel()
	draft, genErr := s.AI.Generate(generateCtx, r.Day, allowed)
	result, invalid := draft.Build(allowed, r.Recent)
	success := genErr == nil && invalid == nil

	// Complete or release our own reservation even if the phone disconnects.
	finishCtx, stop := context.WithTimeout(context.WithoutCancel(ctx), 8*time.Second)
	defer stop()
	err = s.Store.Update(finishCtx, key, func(st *State) (bool, error) {
		if st.Lease != lease {
			return false, ErrBusy
		}
		st.Lease, st.Until = "", time.Time{}
		if success {
			st.Assignment = domain.Assignment{Challenge: result, ReplacedID: r.PreviousID}
		}
		return true, nil
	})
	if err != nil {
		return domain.Challenge{}, err
	}
	if !success {
		return domain.Challenge{}, ErrGeneration
	}
	return result, nil
}
