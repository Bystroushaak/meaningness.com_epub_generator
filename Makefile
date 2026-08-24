# Mirror meaningness.com and turn it into an epub.
#
# The targets are real files, so nothing is downloaded or rebuilt unless it
# actually needs to be. Run `make help` for the list.

MIRROR   := mirror/meaningness.com
EPUB     := meaningness.epub
POLISHED := meaningness_clean.epub

WGET_FLAGS := --recursive --level 1 --page-requisites --convert-links \
              --adjust-extension --wait=1 --random-wait

.DEFAULT_GOAL := help
.DELETE_ON_ERROR:
.PHONY: help download epub polish refresh clean distclean tools

help:
	@echo "meaningness.com ebook generator"
	@echo
	@echo "  make download   Mirror the site into ./$(MIRROR)/ (skipped if present)."
	@echo "  make epub       Build $(EPUB) from the mirror."
	@echo "  make polish     Post-process $(EPUB) with calibre into $(POLISHED)."
	@echo "  make refresh    Throw the mirror away and download it again."
	@echo "  make clean      Remove generated books and the image cache."
	@echo "  make distclean  Also remove the downloaded mirror."
	@echo "  make tools      Check that uv, wget and calibre are available."

# wget writes the whole tree, but index.html is what the generator starts from,
# so it stands in for "the mirror exists".
$(MIRROR)/index.html:
	@command -v wget >/dev/null || { echo "wget is not installed"; exit 1; }
	wget $(WGET_FLAGS) --directory-prefix mirror https://meaningness.com/

download: $(MIRROR)/index.html

# Rebuilt whenever the generator or the mirror changes.
$(EPUB): make.py $(MIRROR)/index.html
	@command -v uv >/dev/null || { echo "uv is not installed, see README"; exit 1; }
	uv run make.py "$(MIRROR)" -o "$(EPUB)"

epub: $(EPUB)

$(POLISHED): $(EPUB)
	@command -v ebook-convert >/dev/null || { echo "calibre is not installed"; exit 1; }
	ebook-convert "$(EPUB)" "$(POLISHED)"

polish: $(POLISHED)

refresh:
	rm -rf mirror
	$(MAKE) download

clean:
	rm -f "$(EPUB)" "$(POLISHED)"
	rm -rf tmp_images

distclean: clean
	rm -rf mirror

tools:
	@command -v uv            >/dev/null && echo "uv            ok" || echo "uv            MISSING"
	@command -v wget          >/dev/null && echo "wget          ok" || echo "wget          MISSING"
	@command -v ebook-convert >/dev/null && echo "ebook-convert ok" || echo "ebook-convert MISSING (optional)"
