# BloodKV. The only thing needed to build is the Blood toolchain: https://github.com/anomalyco/blood
BLOOD ?= $(or $(shell command -v blood 2> /dev/null),$(HOME)/.blood/bin/blood)
PREFIX ?= /usr/local
SO := $(if $(filter Darwin,$(shell uname)),dylib,so)
SRC := $(wildcard engine/*.blood store/*.blood lua/*.blood server/*.blood pocket/*.blood embed/*.blood wasm/*.blood) workspace.blood

.PHONY: all lib wasm playground test install clean
all: build/bloodkv

build/bloodkv: $(SRC) server/look.blood
	@mkdir -p build
	$(BLOOD) build server.main --lto thin -o $@

# the C library, build/bloodkv.h next to it
lib: build/libbloodkv.$(SO)
build/libbloodkv.$(SO): $(SRC)
	@mkdir -p build
	$(BLOOD) build embed --release --emit cdylib --emit-header build/bloodkv.h --rt-prefix bkv -o $@

# for browsers and everything else that runs WebAssembly; wasm/bloodkv.mjs is the way in from JavaScript
wasm: build/bloodkv.wasm
build/bloodkv.wasm: $(SRC)
	@mkdir -p build
	$(BLOOD) build wasm --release --opt s --emit cdylib --target wasm32-unknown-unknown -o $@
	@cp wasm/bloodkv.mjs build/

# the dashboard on top of the WebAssembly module: a page that needs no server
playground: wasm
	@mkdir -p build/playground
	@cp build/bloodkv.wasm wasm/bloodkv.mjs examples/playground/play.js web/app.js web/app.css web/logo.svg build/playground/
	@sed -e 's|"/\([a-z]*\.[a-z]*\)"|"./\1"|g' -e 's|<script src="./app.js">|<script type="module" src="./play.js">|' \
	  -e 's|<title>BloodKV|&, in your browser|' -e 's|^  </nav>|    <a href="https://github.com/qnoox/bloodkv">What is this?</a>\n&|' web/index.html > build/playground/index.html

server/look.blood: $(wildcard web/*) tools/gen_web.py
	python3 tools/gen_web.py

test: build/bloodkv
	tests/run.sh build/bloodkv

install: build/bloodkv
	install -d $(DESTDIR)$(PREFIX)/bin
	install build/bloodkv $(DESTDIR)$(PREFIX)/bin/bloodkv

clean:
	$(RM) -r build
