package films

import (
	"bytes"
	"fmt"
	"hash/crc32"
	"strconv"
	"strings"
)

const yencLineLen = 128

// YencMeta is the parsed header/trailer metadata of a yEnc article.
type YencMeta struct {
	Name        string
	Size        int64
	Part        int
	Total       int
	Line        int
	Begin       int64 // 1-based as in =ypart
	End         int64
	YendSize    int64
	PCRC32      uint32
	HasPCRC32   bool
	CRC32       uint32
	HasCRC32    bool
	ActualCRC32 uint32
	CRCOK       bool
	SizeOK      bool
}

func needsYencEscape(b byte) bool {
	switch b {
	case 0x00, '\n', '\r', '=', '\t', ' ':
		return true
	default:
		return false
	}
}

func encodeYencLines(data []byte, lineLen int) []byte {
	enc := make([]byte, 0, len(data)+len(data)/32)
	for _, b := range data {
		v := b + 42
		if needsYencEscape(v) {
			enc = append(enc, '=', v+64)
		} else {
			enc = append(enc, v)
		}
	}
	if len(enc) == 0 {
		return nil
	}
	out := make([]byte, 0, len(enc)+(len(enc)/lineLen+1)*2)
	for pos := 0; pos < len(enc); {
		end := min(pos+lineLen, len(enc))
		// Never split an escape pair across CRLF.
		if end < len(enc) && enc[end-1] == '=' {
			end++
		}
		out = append(out, enc[pos:end]...)
		out = append(out, '\r', '\n')
		pos = end
	}
	return out
}

// EncodeYencPart builds a raw (un-dot-stuffed) multi-part yEnc body for data at 0-based file offset begin.
func EncodeYencPart(data []byte, name string, part, total int, begin, fileSize int64, fileCRC32 *uint32) []byte {
	end := begin + int64(len(data))
	pcrc := crc32.ChecksumIEEE(data)

	var b bytes.Buffer
	fmt.Fprintf(&b, "=ybegin part=%d total=%d line=%d size=%d name=%s\r\n", part, total, yencLineLen, fileSize, name)
	fmt.Fprintf(&b, "=ypart begin=%d end=%d\r\n", begin+1, end)
	b.Write(encodeYencLines(data, yencLineLen))
	if fileCRC32 != nil {
		fmt.Fprintf(&b, "=yend size=%d part=%d pcrc32=%08x crc32=%08x\r\n", len(data), part, pcrc, *fileCRC32)
	} else {
		fmt.Fprintf(&b, "=yend size=%d part=%d pcrc32=%08x\r\n", len(data), part, pcrc)
	}
	return b.Bytes()
}

// DotStuff applies NNTP multiline dot-stuffing and appends the terminating ".\r\n".
func DotStuff(body []byte) []byte {
	raw := body
	if !bytes.HasSuffix(raw, []byte("\r\n")) {
		raw = append(append([]byte(nil), raw...), '\r', '\n')
	}
	out := make([]byte, 0, len(raw)+16)
	atLineStart := true
	for i := 0; i < len(raw); i++ {
		c := raw[i]
		if atLineStart && c == '.' {
			out = append(out, '.')
		}
		out = append(out, c)
		atLineStart = c == '\n'
	}
	out = append(out, '.', '\r', '\n')
	return out
}

// UnDotStuff reverses DotStuff, stripping the terminating ".\r\n" and undoing leading ".." lines.
func UnDotStuff(stuffed []byte) ([]byte, error) {
	if !bytes.HasSuffix(stuffed, []byte("\r\n.\r\n")) && !bytes.Equal(stuffed, []byte(".\r\n")) {
		return nil, fmt.Errorf("missing NNTP terminator")
	}
	body := stuffed[:len(stuffed)-3]
	out := make([]byte, 0, len(body))
	for len(body) > 0 {
		idx := bytes.Index(body, []byte("\r\n"))
		var line []byte
		if idx < 0 {
			line = body
			body = nil
		} else {
			line = body[:idx+2]
			body = body[idx+2:]
		}
		if len(line) >= 2 && line[0] == '.' && line[1] == '.' {
			line = line[1:]
		}
		out = append(out, line...)
	}
	return out, nil
}

func parseYencKV(line string) map[string]string {
	kv := make(map[string]string)
	if before, after, ok := strings.Cut(line, " name="); ok {
		line = before
		kv["name"] = after
	}
	fields := strings.Fields(line)
	for _, tok := range fields[1:] {
		if k, v, ok := strings.Cut(tok, "="); ok {
			kv[k] = v
		}
	}
	return kv
}

// DecodeYenc decodes a raw (already un-dot-stuffed) yEnc article body and checks its CRC32 and size.
func DecodeYenc(raw []byte) ([]byte, YencMeta, error) {
	var meta YencMeta
	var enc bytes.Buffer
	inBody := false

	norm := bytes.ReplaceAll(raw, []byte("\r\n"), []byte("\n"))
	for _, line := range bytes.Split(norm, []byte("\n")) {
		switch {
		case bytes.HasPrefix(line, []byte("=ybegin ")):
			kv := parseYencKV(string(line))
			meta.Name = kv["name"]
			meta.Size, _ = strconv.ParseInt(kv["size"], 10, 64)
			meta.Part, _ = strconv.Atoi(kv["part"])
			meta.Total, _ = strconv.Atoi(kv["total"])
			meta.Line, _ = strconv.Atoi(kv["line"])
			inBody = true
		case bytes.HasPrefix(line, []byte("=ypart ")):
			kv := parseYencKV(string(line))
			meta.Begin, _ = strconv.ParseInt(kv["begin"], 10, 64)
			meta.End, _ = strconv.ParseInt(kv["end"], 10, 64)
		case bytes.HasPrefix(line, []byte("=yend")):
			kv := parseYencKV(string(line))
			if s, ok := kv["size"]; ok {
				meta.YendSize, _ = strconv.ParseInt(s, 10, 64)
			} else {
				meta.YendSize = -1
			}
			if s, ok := kv["pcrc32"]; ok {
				v, err := strconv.ParseUint(s, 16, 32)
				if err != nil {
					return nil, meta, fmt.Errorf("bad pcrc32 %q: %w", s, err)
				}
				meta.PCRC32 = uint32(v)
				meta.HasPCRC32 = true
			}
			if s, ok := kv["crc32"]; ok {
				v, err := strconv.ParseUint(s, 16, 32)
				if err != nil {
					return nil, meta, fmt.Errorf("bad crc32 %q: %w", s, err)
				}
				meta.CRC32 = uint32(v)
				meta.HasCRC32 = true
			}
			inBody = false
		case inBody:
			enc.Write(line)
		}
	}

	rawEnc := enc.Bytes()
	dec := make([]byte, 0, len(rawEnc))
	for i := 0; i < len(rawEnc); i++ {
		b := rawEnc[i]
		if b == '=' {
			i++
			if i >= len(rawEnc) {
				return nil, meta, fmt.Errorf("dangling yEnc escape")
			}
			b = rawEnc[i] - 64
		}
		dec = append(dec, b-42)
	}

	meta.ActualCRC32 = crc32.ChecksumIEEE(dec)
	if meta.HasPCRC32 {
		meta.CRCOK = meta.PCRC32 == meta.ActualCRC32
	} else if meta.HasCRC32 && (meta.Total == 0 || meta.Total == 1) {
		meta.CRCOK = meta.CRC32 == meta.ActualCRC32
	}
	meta.SizeOK = meta.YendSize == int64(len(dec))
	return dec, meta, nil
}
