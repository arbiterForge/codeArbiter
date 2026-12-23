package contextdocument

import (
	"strings"
	"testing"
)

func TestConfigOnlyControlsPreservesNestedScopeBlocks(t *testing.T) {
	source := []byte("# Security controls\n\n<!-- migration-paths -->\n+ db/**\n<!-- ci-paths -->\n+ .github/**\n<!-- /ci-paths -->\n<!-- /migration-paths -->\n")
	output, err := ConfigOnlyControls(source)
	if err != nil {
		t.Fatal(err)
	}
	converted := string(output)
	for _, want := range []string{"<!-- migration-paths -->", "<!-- /migration-paths -->", "<!-- ci-paths -->", "<!-- /ci-paths -->"} {
		if !strings.Contains(converted, want) {
			t.Fatalf("conversion dropped an operative scope delimiter %q: %s", want, converted)
		}
	}
}

func TestHeadingOnlyMarkdownHasContent(t *testing.T) {
	if !HasContent([]byte("# Never commit secrets\n"), 0) {
		t.Fatal("a heading that states a rule was treated as empty content")
	}
}

func TestHasContentKeepsTextAfterComments(t *testing.T) {
	for _, source := range []string{
		"<!-- explanation --> Never log tokens\n",
		"<!-- explanation\ncontinued --> Never log tokens\n",
		"<!-- unfinished comment\nNever log tokens\n",
	} {
		if !HasContent([]byte(source), 0) {
			t.Fatalf("visible or uncertain Markdown was treated as empty: %q", source)
		}
	}
}

func TestConfigOnlyControlsRejectsMismatchedScopeBlocks(t *testing.T) {
	_, err := ConfigOnlyControls([]byte("<!-- migration-paths -->\n+ db/**\n<!-- /ci-paths -->\n"))
	if err == nil {
		t.Fatal("mismatched scope tags could remove operative configuration")
	}
}

func TestSectionsHandlesEmptyOptionalSource(t *testing.T) {
	sections, err := Sections(nil, 0, "Tech stack")
	if err != nil || len(sections) != 0 {
		t.Fatalf("empty optional document: sections=%v err=%v", sections, err)
	}
}

func TestSectionsDistinguishesGenericTitleFromRuleHeading(t *testing.T) {
	sections, err := Sections([]byte("# Security controls\n\n## Never commit secrets\n"), 0, "Security controls")
	if err != nil || len(sections) != 2 || sections[0].Content || !sections[1].Content {
		t.Fatalf("section content classification: sections=%v err=%v", sections, err)
	}
}

func TestInitializationRetiresOnlyGeneratedOnboardingText(t *testing.T) {
	const header = "---\narbiter: enabled\nstage: 1\ncontext-format: html\n---\n\n# Project: Example\n\n"
	const stub = "<!-- This .codearbiter/ directory is the root-level project-state store. It lives\noutside .claude/ so it survives even if the codeArbiter plugin is uninstalled.\nThe `arbiter: enabled` frontmatter above is the activation flag.\n\nThis CONTEXT.md is a stub: it carries no initialization sentinel yet, so the\norchestrator routes you to /ca:create-context (if source already exists) or\n/ca:decompose (greenfield) to populate the real project context. That flow writes\nthe sentinel and normal operation begins. -->\n\n_Not yet initialized. Run /ca:create-context or /ca:decompose to populate._\n"
	for _, eol := range []string{"\n", "\r\n"} {
		for _, custom := range []bool{false, true} {
			body := stub
			if custom {
				body = strings.Replace(body, "Not yet initialized", "Custom introduction", 1)
			}
			raw := strings.ReplaceAll(header+body+"Keep this note.\n", "\n", eol)
			out, err := MarkerInsert([]byte(raw))
			if err != nil {
				t.Fatal(err)
			}
			legacy := strings.Replace(raw, "---"+eol+eol, "---"+eol+"<!--INITIALIZED-->"+eol+eol, 1)
			repaired, repairErr := MarkerInsert([]byte(legacy))
			if custom {
				if repairErr == nil {
					t.Fatal("already initialized custom context must not be rewritten")
				}
			} else {
				if repairErr != nil || string(repaired) != string(out) {
					t.Fatalf("legacy scaffold repair failed: %v", repairErr)
				}
				if _, err := MarkerInsert(append(repaired, []byte("<!--INITIALIZED-->"+eol)...)); err == nil {
					t.Fatal("duplicate marker accepted")
				}
			}
			text := string(out)
			if strings.Count(text, "<!--INITIALIZED-->") != 1 || !strings.Contains(text, "Keep this note.") ||
				strings.Contains(text, "This CONTEXT.md is a stub") != custom {
				t.Fatalf("unexpected initialization output %q", text)
			}
		}
	}
}
