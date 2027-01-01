# BloodKV. The only thing needed to build is the Blood toolchain: https://github.com/anomalyco/blood
BLOOD ?= $(or $(shell command -v blood 2> /dev/null),$(HOME)/.blood/bin/blood)
PREFIX ?= /usr/local
SO := $(if $(filter Darwin,$(shell uname)),dylib,so)
SRC := $(filter-out server/page.blood,$(wildcard engine/*.blood store/*.blood lua/*.blood sentinel/*.blood cluster/*.blood tables/*.blood sql/*.blood desk/*.blood live/*.blood server/*.blood pocket/*.blood home/*.blood embed/*.blood wasm/*.blood)) workspace.blood

# What comes out runs on every 64-bit x86 and ARM processor. `make CPU=native` is for this machine only and
# makes the most of it; any name Clang knows will do. A Mac has just one kind.
CPU ?= $(if $(filter Linux,$(shell uname)),$(if $(filter x86_64,$(shell uname -m)),x86-64,generic))
FOR_CPU := $(if $(CPU),BLOOD_CPU=$(CPU))

# x86_64 or arm64, for portable and static
ARCH ?= $(if $(filter x86_64 amd64,$(shell uname -m)),x86_64,arm64)
PLATFORM := linux-$(if $(filter x86_64,$(ARCH)),amd64,arm64)

.PHONY: all tuned lib wasm playground portable static test install clean ready FORCE
all: build/bloodkv

# Every package is read, whatever gets built, and the server names a file that is too large for the repository:
# server/page.blood. An empty one will do until the real one is there.
ready:
	@[ -f server/page.blood ] || python3 tools/gen_web.py

# changes when CPU does, so that everything gets built again
build/cpu: FORCE
	@mkdir -p build
	@echo "$(CPU)" | cmp -s - $@ || echo "$(CPU)" > $@

build/bloodkv: $(SRC) server/look.blood server/page.blood build/cpu
	$(FOR_CPU) $(BLOOD) build server.main --lto thin -o $@

# The same program, but 10 to 20 % faster with the usual commands: one that counts is built first and has to work for half a minute.
# Then the compiler knows what runs all the time. Takes Clang's profile runtime and llvm-profdata, and about ten minutes.
# Blood takes the newest Clang there is, BLOOD_CC says which other one. The llvm-profdata has to be of the same version.
PROFDATA ?= $(or $(shell command -v "$(subst clang,llvm-profdata,$(BLOOD_CC))" || command -v llvm-profdata-18 || command -v llvm-profdata),llvm-profdata)
tuned: build/tuned/bloodkv.profdata
	$(FOR_CPU) $(BLOOD) build server.main --lto thin --pgo use=$< -o build/bloodkv
build/tuned/bloodkv.profdata: $(SRC) server/look.blood server/page.blood build/cpu tools/train.py
	@mkdir -p build/tuned
	$(FOR_CPU) $(BLOOD) build server.main --lto thin --pgo generate=$(CURDIR)/build/tuned/raw -o build/tuned/bloodkv \
	  || { echo "Is libclang_rt.profile missing? Install it for this Clang, or take another one: make tuned BLOOD_CC=/usr/bin/clang-18"; exit 1; }
	PROFDATA=$(PROFDATA) python3 tools/train.py build/tuned/bloodkv build/tuned

# for other machines than this one, see docs/install.md; with PGO=build/tuned/bloodkv.profdata they are tuned, too
portable: server/look.blood server/page.blood
	@mkdir -p build/$(PLATFORM)
	BLOOD=$(BLOOD) tools/portable.sh glibc $(ARCH) build/$(PLATFORM)/bloodkv
static: server/look.blood server/page.blood
	@mkdir -p build/$(PLATFORM)
	BLOOD=$(BLOOD) tools/portable.sh static $(ARCH) build/$(PLATFORM)/bloodkv-static

# the C library, build/bloodkv.h next to it, and one with SQL for whoever wants that, build/bloodkv-sql.h
lib: build/libbloodkv.$(SO) build/libbloodkv-sql.$(SO)
build/libbloodkv.$(SO): $(SRC) build/cpu | ready
	$(FOR_CPU) $(BLOOD) build embed --release --emit cdylib --emit-header build/bloodkv.h --rt-prefix bkv -o $@

SQL := $(wildcard engine/*.blood pocket/*.blood tables/*.blood sql/*.blood desk/*.blood live/*.blood) workspace.blood
build/libbloodkv-sql.$(SO): $(SQL) $(wildcard embedsql/*) build/cpu | ready
	$(FOR_CPU) $(BLOOD) build embedsql --release --emit cdylib --emit-header build/bloodkv-sql.h --rt-prefix bks -o $@
	@cat embedsql/ask.h >> build/bloodkv-sql.h

# for browsers and everything else that runs WebAssembly; wasm/bloodkv.mjs is the way in from JavaScript
wasm: build/bloodkv.wasm build/bloodkv-sql.wasm
build/bloodkv.wasm: $(SRC) | ready
	@mkdir -p build
	$(BLOOD) build wasm --release --opt s --emit cdylib --target wasm32-unknown-unknown -o $@
	@cp wasm/bloodkv.mjs wasm/bloodkv-sql.mjs build/
build/bloodkv-sql.wasm: $(SQL) $(wildcard wasmsql/*) | ready
	@mkdir -p build
	$(BLOOD) build wasmsql --release --opt s --emit cdylib --target wasm32-unknown-unknown -o $@

# what the tests of files and of SQL ask, tests/tables
build/desk: $(wildcard tables/*.blood sql/*.blood desk/*.blood probe/*.blood) workspace.blood | ready
	@mkdir -p build
	$(BLOOD) build probe.main --lto off --opt 1 -o $@

# the dashboard on top of the WebAssembly module: a page that needs no server
playground: wasm build/sql-alone.wasm
	@mkdir -p build/playground
	@cp build/bloodkv.wasm wasm/bloodkv.mjs examples/playground/play.js web/app.js web/app.css web/bench.js web/bench.css web/plot.js web/board.js web/note.js web/kinds.js web/engine.js web/logo.svg docs/images/social.png LICENSE NOTICE build/playground/
	@python3 tools/gen_web.py --pack build/sql-alone.wasm build/playground/sql.lz
	@sed -E -e '/<title>/r examples/playground/head.html' -e 's#"/([a-z]*\.[a-z]*)"#"./\1"#g' -e 's#<script src="./app.js">#<script type="module" src="./play.js">#' -e '/<script src="\.\/(plot|board|note|kinds|bench)\.js">/d' \
	  -e 's#<title>BloodKV#&, in your browser#' -e 's#^  </nav>#    <a href="https://github.com/qnoox/bloodkv">What is this?</a>&#' web/index.html > build/playground/index.html

server/look.blood: $(wildcard web/*) tools/gen_web.py
	python3 tools/gen_web.py

# SQL for the page of the server, as WebAssembly. Only what is packed into server/page.blood is needed later.
build/sql.wasm: $(wildcard tables/*.blood sql/*.blood desk/*.blood page/*.blood) workspace.blood | ready
	@mkdir -p build
	$(BLOOD) build page --release --opt s --emit cdylib --target wasm32-unknown-unknown -o build/sql.wasm
server/page.blood: build/sql.wasm tools/gen_web.py
	python3 tools/gen_web.py
	@touch $@
# The same for the page that needs no server: it can also see the keys that are in there.
build/sql-alone.wasm: $(SQL) $(wildcard page/*.blood alone/*.blood) | ready
	@mkdir -p build
	$(BLOOD) build alone --release --opt s --emit cdylib --target wasm32-unknown-unknown -o $@

test: build/bloodkv
	tests/run.sh build/bloodkv

install: build/bloodkv
	install -d $(DESTDIR)$(PREFIX)/bin
	install build/bloodkv $(DESTDIR)$(PREFIX)/bin/bloodkv

clean:
	$(RM) -r build
