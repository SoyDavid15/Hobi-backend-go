package storage

import (
	"context"

	"cloud.google.com/go/firestore"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	"hobi/internal/application"
)

type Firestore struct{ DB *firestore.Client }

func (f Firestore) Update(ctx context.Context, key string, change func(*application.State) (bool, error)) error {
	ref := f.DB.Collection("dailyChallenges").Doc(key)
	return f.DB.RunTransaction(ctx, func(ctx context.Context, tx *firestore.Transaction) error {
		var st application.State
		doc, err := tx.Get(ref)
		if err == nil {
			if err := doc.DataTo(&st); err != nil {
				return err
			}
		} else if status.Code(err) != codes.NotFound {
			return err
		}
		save, err := change(&st)
		if err != nil || !save {
			return err
		}
		return tx.Set(ref, st)
	})
}
