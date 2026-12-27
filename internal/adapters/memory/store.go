package memory

import (
	"context"
	"sync"

	"hobi/internal/application"
)

type Store struct {
	mu     sync.Mutex
	states map[string]application.State
}

func (m *Store) Update(ctx context.Context, key string, change func(*application.State) (bool, error)) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if err := ctx.Err(); err != nil {
		return err
	}
	if m.states == nil {
		m.states = make(map[string]application.State)
	}
	value := m.states[key]
	save, err := change(&value)
	if save && err == nil {
		m.states[key] = value
	}
	return err
}
