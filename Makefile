.PHONY: all build clean

all: build

build:
	clang -O2 -Wall -Wextra -o fastascan fastascan.c

clean:
	rm -f fastascan
