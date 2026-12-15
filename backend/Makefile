CFLAGS ?= -O2 -Wall -Wextra -std=gnu17
LDLIBS := -lmnl

# Packaged builds use libnftables in-process. Developer machines with only
# the nft command retain the compatible command-line path.
NFT_LIBS := $(shell pkg-config --libs libnftables 2>/dev/null)
ifneq ($(strip $(NFT_LIBS)),)
CPPFLAGS += -DEXL_LIBNFTABLES $(shell pkg-config --cflags libnftables)
LDLIBS += $(NFT_LIBS)
endif

exitlag-netd: exitlag-netd.c protocol.h Makefile
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ exitlag-netd.c $(LDLIBS)

clean:
	rm -f exitlag-netd

.PHONY: clean
