package nim

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"
	"sync/atomic"

	"hobi/internal/domain"
)

const endpoint = "https://integrate.api.nvidia.com/v1/chat/completions"
const instructions = `Genera un reto diario creativo en español para principiantes.
Elige exactamente un pasatiempo de la lista y conserva su nombre. Usa materiales cotidianos.
Evita riesgos, gastos, datos personales y fotografiar personas. Indica una duración entera de 5 a 15 minutos.
Escribe exactamente tres pasos. El tercero debe pedir una foto del resultado como evidencia.
Responde solo con un objeto JSON sin Markdown, siguiendo este formato:
{"hobby":"...","title":"...","description":"...","minutes":10,"place":"...","steps":["...","...","..."]}`

type Client struct {
	http      *http.Client
	keys      []string
	model     string
	preferred atomic.Uint32
}

func New(keys []string, model string) *Client {
	return &Client{keys: keys, model: model, http: &http.Client{
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}}
}

func (c *Client) Generate(ctx context.Context, day string, interests []string) (domain.Draft, error) {
	input, _ := json.Marshal(map[string]any{"day": day, "interests": interests})
	payload, _ := json.Marshal(map[string]any{
		"model": c.model, "stream": false, "temperature": 0.8, "max_tokens": 600,
		"messages": []map[string]string{{"role": "system", "content": instructions}, {"role": "user", "content": string(input)}},
	})
	start := int(c.preferred.Load())
	for i := range c.keys {
		slot := (start + i) % len(c.keys)
		req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(payload))
		if err != nil {
			return domain.Draft{}, err
		}
		req.Header.Set("Authorization", "Bearer "+c.keys[slot])
		req.Header.Set("Content-Type", "application/json")
		res, err := c.http.Do(req)
		if err != nil {
			return domain.Draft{}, err
		}
		if res.StatusCode != http.StatusOK {
			res.Body.Close()
			// Only rotate rejected credentials. Respect quotas and avoid duplicate charges.
			if res.StatusCode == 401 || res.StatusCode == 403 {
				continue
			}
			return domain.Draft{}, errors.New("NIM unavailable")
		}
		defer res.Body.Close()
		c.preferred.Store(uint32(slot))
		return decode(res.Body)
	}
	return domain.Draft{}, errors.New("NIM authorization failed")
}

func decode(body io.Reader) (domain.Draft, error) {
	var response struct {
		Choices []struct{ Message struct{ Content string } }
	}
	if err := json.NewDecoder(io.LimitReader(body, 65536)).Decode(&response); err != nil || len(response.Choices) == 0 {
		return domain.Draft{}, errors.New("invalid NIM response")
	}
	content := strings.TrimSpace(response.Choices[0].Message.Content)
	content = strings.TrimPrefix(content, "```json")
	content = strings.Trim(content, "` \n\r\t")
	var draft domain.Draft
	decoder := json.NewDecoder(strings.NewReader(content))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&draft) != nil || decoder.Decode(new(any)) != io.EOF {
		return domain.Draft{}, errors.New("invalid challenge JSON")
	}
	return draft, nil
}
