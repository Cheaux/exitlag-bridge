/* SPDX-License-Identifier: GPL-3.0-only */
#include <X11/Xatom.h>
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <signal.h>
#include <stdio.h>
#include <strings.h>
#include <sys/prctl.h>
#include <unistd.h>

static int handle_x_error(Display *display, XErrorEvent *event)
{
    (void)display;
    /* A window can close while its request is in the queue. */
    if (event->error_code != BadWindow)
        fprintf(stderr, "ExitLag minimize listener: X11 error %u\n", event->error_code);
    return 0;
}

static unsigned long exitlag_pid(Display *display, Window window, Atom pid_atom)
{
    XClassHint hint = {0};
    if (!XGetClassHint(display, window, &hint))
        return 0;
    int is_exitlag = hint.res_class && strcasecmp(hint.res_class, "exitlag.exe") == 0;
    if (hint.res_name) XFree(hint.res_name);
    if (hint.res_class) XFree(hint.res_class);
    if (!is_exitlag)
        return 0;

    Atom type;
    int format;
    unsigned long count, remaining, pid = 0;
    unsigned char *value = NULL;
    if (XGetWindowProperty(display, window, pid_atom, 0, 1, False, XA_CARDINAL,
                           &type, &format, &count, &remaining, &value) == Success &&
        type == XA_CARDINAL && format == 32 && count == 1 && value)
        pid = *(unsigned long *)value;
    if (value) XFree(value);
    return pid;
}

int main(void)
{
    /* Exit with the tray process, even if it was killed before Qt cleaned up. */
    pid_t parent = getppid();
    if (parent == 1 || prctl(PR_SET_PDEATHSIG, SIGTERM) != 0 || getppid() != parent)
        return 1;
    Display *display = XOpenDisplay(NULL);
    if (!display) {
        fputs("ExitLag minimize listener: cannot open the XWayland display\n", stderr);
        return 1;
    }
    XSetErrorHandler(handle_x_error);
    Atom state = XInternAtom(display, "WM_CHANGE_STATE", False);
    Atom pid_atom = XInternAtom(display, "_NET_WM_PID", False);
    /* Observe requests without taking over the window manager's selection. */
    XSelectInput(display, DefaultRootWindow(display), SubstructureNotifyMask);
    XFlush(display);
    setvbuf(stdout, NULL, _IOLBF, 0);
    for (;;) {
        XEvent event;
        XNextEvent(display, &event);
        if (event.type != ClientMessage || event.xclient.message_type != state ||
            event.xclient.format != 32 || event.xclient.data.l[0] != IconicState)
            continue;
        unsigned long pid = exitlag_pid(display, event.xclient.window, pid_atom);
        if (pid) printf("%lu\n", pid);
    }
}
