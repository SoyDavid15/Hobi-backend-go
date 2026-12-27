package main

import (
	"context"
	"crypto/subtle"
	"errors"
	"log"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	firebase "firebase.google.com/go/v4"
	"github.com/joho/godotenv"

	"hobi/internal/adapters/httpapi"
	"hobi/internal/adapters/memory"
	"hobi/internal/adapters/nim"
	"hobi/internal/adapters/storage"
	"hobi/internal/application"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	production := os.Getenv("K_SERVICE") != "" || os.Getenv("APP_ENV") == "production"
	if !production {
		if err := godotenv.Load(); err != nil && !os.IsNotExist(err) {
			log.Fatal("Archivo .env inválido")
		}
	}
	port := os.Getenv("PORT")
	if port == "" {
		port = "8787"
	}
	host := "127.0.0.1"
	service := application.Daily{Now: time.Now}
	keys := strings.FieldsFunc(os.Getenv("NVIDIA_API_KEYS"), func(r rune) bool { return r == ',' || r == ' ' || r == '\n' || r == '\t' || r == '\r' })
	if len(keys) > 0 {
		model := os.Getenv("NVIDIA_MODEL")
		if model == "" {
			model = "meta/llama-3.3-70b-instruct"
		}
		service.AI = nim.New(keys, model)
	}
	var auth httpapi.Authenticate
	if production {
		project := os.Getenv("GOOGLE_CLOUD_PROJECT")
		if project == "" || service.AI == nil || os.Getenv("FIREBASE_AUTH_EMULATOR_HOST") != "" || os.Getenv("FIRESTORE_EMULATOR_HOST") != "" {
			log.Fatal("Producción requiere GOOGLE_CLOUD_PROJECT, NVIDIA_API_KEYS y Firebase sin emuladores")
		}
		app, err := firebase.NewApp(ctx, &firebase.Config{ProjectID: project})
		if err != nil {
			log.Fatal("Error de configuración de Firebase")
		}
		verifier, err := app.Auth(ctx)
		if err != nil {
			log.Fatal("Firebase Auth no disponible")
		}
		db, err := app.Firestore(ctx)
		if err != nil {
			log.Fatal("Firestore no disponible")
		}
		defer db.Close()
		service.Store = storage.Firestore{DB: db}
		auth = func(ctx context.Context, bearer string) (string, error) {
			token, err := verifier.VerifyIDToken(ctx, bearer)
			if err != nil {
				return "", err
			}
			return token.UID, nil
		}
		host = "0.0.0.0"
	} else {
		token := os.Getenv("LOCAL_TOKEN")
		if len(token) < 32 {
			log.Fatal("Configura LOCAL_TOKEN con al menos 32 caracteres")
		}
		service.Store = &memory.Store{}
		auth = func(_ context.Context, bearer string) (string, error) {
			if subtle.ConstantTimeCompare([]byte(bearer), []byte(token)) != 1 {
				return "", errors.New("unauthorized")
			}
			return "local", nil
		}
	}
	srv := &http.Server{Addr: host + ":" + port, Handler: httpapi.Router(service, auth),
		ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 70 * time.Second, IdleTimeout: 60 * time.Second}
	go func() {
		log.Print("Hobi API en ", srv.Addr)
		if err := srv.ListenAndServe(); !errors.Is(err, http.ErrServerClosed) {
			log.Fatal(err)
		}
	}()
	<-ctx.Done()
	shutdown, cancel := context.WithTimeout(context.Background(), 9*time.Second)
	defer cancel()
	if err := srv.Shutdown(shutdown); err != nil {
		log.Print("Tiempo de cierre agotado")
	}
}
