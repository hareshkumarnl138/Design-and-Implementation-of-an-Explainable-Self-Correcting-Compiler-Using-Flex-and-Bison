#include "semantic.h"
#include "diag.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct Symbol {
    char *name, *type;
    int is_function, initialized;
    size_t parameter_count;
    char **parameter_types;
    SrcLoc loc;
    struct Symbol *next;
} Symbol;
typedef struct Scope { struct Scope *parent; Symbol *symbols; } Scope;

static const char *active_return_type;
static int active_loop_depth;

static void *checked_calloc(size_t n, size_t size) {
    void *p = calloc(n, size);
    if (!p && n) { fputs("out of memory\n", stderr); exit(2); }
    return p;
}
static char *copy_string(const char *s) {
    char *p = strdup(s ? s : "int");
    if (!p) { fputs("out of memory\n", stderr); exit(2); }
    return p;
}
static Scope *scope_new(Scope *parent) {
    Scope *s = checked_calloc(1, sizeof *s);
    s->parent = parent;
    return s;
}
static void scope_free(Scope *s) {
    if (!s) return;
    Symbol *x = s->symbols;
    while (x) {
        Symbol *next = x->next;
        for (size_t i = 0; i < x->parameter_count; ++i) free(x->parameter_types[i]);
        free(x->parameter_types);
        free(x->name); free(x->type); free(x);
        x = next;
    }
    free(s);
}
static Symbol *lookup(Scope *s, const char *name) {
    for (; s; s = s->parent)
        for (Symbol *x = s->symbols; x; x = x->next)
            if (!strcmp(x->name, name ? name : "")) return x;
    return NULL;
}
static Symbol *declare(Scope *s, const char *name, const char *type,
                       int is_function, int initialized, SrcLoc loc) {
    for (Symbol *x = s->symbols; x; x = x->next) {
        if (!strcmp(x->name, name)) {
            diag_add("SEM001", SEV_ERROR, loc, name,
                     "Redeclaration of '%s' in the same scope", name);
            return x;
        }
    }
    Symbol *x = checked_calloc(1, sizeof *x);
    x->name = copy_string(name); x->type = copy_string(type);
    x->is_function = is_function; x->initialized = initialized; x->loc = loc;
    x->next = s->symbols; s->symbols = x;
    return x;
}
static const char *type_of(const AstNode *n) { return n && n->text ? n->text : "int"; }
static int numeric(const char *t) {
    return t && (!strcmp(t,"int") || !strcmp(t,"float") ||
                 !strcmp(t,"double") || !strcmp(t,"char"));
}
static int compatible(const char *expected, const char *actual) {
    return !strcmp(expected, actual) || (numeric(expected) && numeric(actual));
}
static const char *promote(const char *a, const char *b) {
    if (!strcmp(a,"double") || !strcmp(b,"double")) return "double";
    if (!strcmp(a,"float") || !strcmp(b,"float")) return "float";
    return "int";
}
static void set_signature(Symbol *symbol, const AstNode *function) {
    const AstNode *list = function->child;
    while (list && list->kind != AST_PARAMETER_LIST) list = list->next;
    if (!list) return;
    size_t count = 0;
    for (const AstNode *p = list->child; p; p = p->next)
        if (p->kind == AST_PARAMETER) ++count;
    symbol->parameter_types = checked_calloc(count, sizeof *symbol->parameter_types);
    symbol->parameter_count = count;
    size_t i = 0;
    for (const AstNode *p = list->child; p; p = p->next)
        if (p->kind == AST_PARAMETER)
            symbol->parameter_types[i++] = copy_string(p->type_name ? p->type_name : "int");
}

typedef struct {
    Symbol *symbol;
    int initialized;
} InitEntry;
typedef struct {
    InitEntry *entries;
    size_t count;
} InitSnapshot;

/* Snapshot only symbols visible at the current program point. Symbols declared
 * in a nested block are owned/freed by that block and are not merged outward. */
static InitSnapshot init_snapshot_take(Scope *scope) {
    InitSnapshot snapshot = {NULL, 0};
    for (Scope *s = scope; s; s = s->parent)
        for (Symbol *x = s->symbols; x; x = x->next)
            if (!x->is_function) ++snapshot.count;
    snapshot.entries = checked_calloc(snapshot.count, sizeof *snapshot.entries);
    size_t i = 0;
    for (Scope *s = scope; s; s = s->parent)
        for (Symbol *x = s->symbols; x; x = x->next)
            if (!x->is_function) {
                snapshot.entries[i].symbol = x;
                snapshot.entries[i].initialized = x->initialized;
                ++i;
            }
    return snapshot;
}
static void init_snapshot_restore(const InitSnapshot *snapshot) {
    for (size_t i = 0; i < snapshot->count; ++i)
        snapshot->entries[i].symbol->initialized =
            snapshot->entries[i].initialized;
}
static int init_snapshot_value(const InitSnapshot *snapshot, size_t index) {
    return snapshot->entries[index].initialized;
}
static void init_snapshot_merge(InitSnapshot *before,
                                const InitSnapshot *then_state,
                                const InitSnapshot *else_state) {
    for (size_t i = 0; i < before->count; ++i) {
        Symbol *symbol = before->entries[i].symbol;
        /* Definite assignment requires the variable to be initialized on
         * every branch that may reach the statement after the conditional. */
        symbol->initialized =
            init_snapshot_value(then_state, i) &&
            init_snapshot_value(else_state, i);
    }
}
static void init_snapshot_free(InitSnapshot *snapshot) {
    free(snapshot->entries);
    snapshot->entries = NULL;
    snapshot->count = 0;
}

/* Return 1/0 for simple compile-time integer/floating literals, otherwise -1. */
static int constant_truth(const AstNode *expression) {
    if (!expression) return -1;
    if (expression->kind == AST_LITERAL && expression->text) {
        char *end = NULL;
        long double value = strtold(expression->text, &end);
        if (end == expression->text) return -1;
        while (*end == 'u' || *end == 'U' || *end == 'l' || *end == 'L' ||
               *end == 'f' || *end == 'F') ++end;
        if (*end != '\0') return -1;
        return value != 0.0L;
    }
    if (expression->kind == AST_UNARY && expression->text &&
        !strcmp(expression->text, "!"))
        return constant_truth(expression->child) < 0 ? -1 :
               !constant_truth(expression->child);
    return -1;
}


static int is_loop_node(const AstNode *node) {
    return node && (node->kind == AST_WHILE ||
                    node->kind == AST_DO_WHILE ||
                    node->kind == AST_FOR);
}

/* A break in a nested loop belongs to that inner loop, not this one. */
static int has_break_for_current_loop(const AstNode *body) {
    if (!body || is_loop_node(body)) return 0;
    if (body->kind == AST_BREAK) return 1;
    for (const AstNode *child = body->child; child; child = child->next) {
        if (is_loop_node(child)) continue;
        if (has_break_for_current_loop(child)) return 1;
    }
    return 0;
}

static const char *expr_type(const AstNode *n, Scope *s);
static void visit_stmt(const AstNode *n, Scope *s);

static void visit_decl(const AstNode *n, Scope *s) {
    const char *decl_type = type_of(n);
    for (const AstNode *d = n->child; d; d = d->next) {
        if (d->kind != AST_DECLARATOR || !d->text) continue;
        Symbol *symbol = declare(s, d->text, decl_type, 0, 0, d->loc);
        if (d->child) {
            const char *actual = expr_type(d->child, s);
            if (symbol) symbol->initialized = 1;
            if (!compatible(decl_type, actual))
                diag_add("SEM004", SEV_WARNING, d->loc, d->text,
                         "Initializer type '%s' may be incompatible with '%s' for '%s'",
                         actual, decl_type, d->text);
        }
    }
}

static const char *expr_type(const AstNode *n, Scope *s) {
    if (!n) return "void";
    switch (n->kind) {
    case AST_LITERAL:
        if (n->text && n->text[0] == '"') return "char*";
        if (n->text && n->text[0] == '\'') return "char";
        if (n->text && strchr(n->text, '.')) return "double";
        return "int";
    case AST_IDENTIFIER: {
        Symbol *x = lookup(s, n->text);
        if (!x) {
            diag_add("SEM002", SEV_ERROR, n->loc, n->text,
                     "Use of undeclared identifier '%s'", n->text ? n->text : "");
            return "int";
        }
        if (x->is_function) {
            diag_add("SEM005", SEV_ERROR, n->loc, n->text,
                     "Function '%s' used without a call", n->text);
            return x->type;
        }
        if (!x->initialized)
            diag_add("SEM013", SEV_WARNING, n->loc, n->text,
                     "Variable '%s' may be read before it is initialized", n->text);
        return x->type;
    }
    case AST_ASSIGNMENT: {
        const AstNode *lhs = n->child, *rhs = lhs ? lhs->next : NULL;
        const char *lt = "int";
        Symbol *target = lhs && lhs->kind == AST_IDENTIFIER ? lookup(s, lhs->text) : NULL;
        if (lhs && lhs->kind == AST_IDENTIFIER) {
            if (!target) {
                diag_add("SEM002", SEV_ERROR, lhs->loc, lhs->text,
                         "Use of undeclared identifier '%s'", lhs->text);
            } else if (target->is_function) {
                diag_add("SEM006", SEV_ERROR, lhs->loc, lhs->text,
                         "Function '%s' is not an assignable variable", lhs->text);
            } else lt = target->type;
        } else if (lhs && lhs->kind == AST_INDEX) {
            lt = expr_type(lhs, s);
        } else {
            if (lhs) (void)expr_type(lhs, s);
            diag_add("SEM006", SEV_ERROR, lhs ? lhs->loc : n->loc,
                     lhs ? lhs->text : NULL, "Left side of assignment is not assignable");
        }
        const char *rt = expr_type(rhs, s);
        if (target && !target->is_function && n->text && strcmp(n->text, "=") &&
            !target->initialized)
            diag_add("SEM013", SEV_WARNING, lhs->loc, lhs->text,
                     "Compound assignment reads '%s' before it is initialized", lhs->text);
        if (target && !target->is_function) target->initialized = 1;
        if (!compatible(lt, rt))
            diag_add("SEM004", SEV_WARNING, n->loc, n->text,
                     "Assignment mixes incompatible types '%s' and '%s'", lt, rt);
        return lt;
    }
    case AST_BINARY: {
        const AstNode *l=n->child, *r=l?l->next:NULL;
        const char *lt=expr_type(l,s), *rt=expr_type(r,s);
        if (n->text && (!strcmp(n->text,"==") || !strcmp(n->text,"!=") ||
            !strcmp(n->text,"<") || !strcmp(n->text,">") ||
            !strcmp(n->text,"<=") || !strcmp(n->text,">=") ||
            !strcmp(n->text,"&&") || !strcmp(n->text,"||"))) return "int";
        if (!numeric(lt) || !numeric(rt))
            diag_add("SEM004", SEV_WARNING, n->loc, n->text,
                     "Operator '%s' applied to types '%s' and '%s'",
                     n->text ? n->text : "?", lt, rt);
        return promote(lt,rt);
    }
    case AST_UNARY: {
        const AstNode *operand=n->child;
        const char *t=expr_type(operand,s);
        if (operand && operand->kind==AST_IDENTIFIER && n->text &&
            (!strcmp(n->text,"++") || !strcmp(n->text,"--") ||
             !strcmp(n->text,"post++") || !strcmp(n->text,"post--"))) {
            Symbol *x=lookup(s,operand->text);
            if (x && !x->is_function) x->initialized=1;
        }
        return t;
    }
    case AST_CALL: {
        const AstNode *callee=n->child;
        Symbol *fn=callee && callee->kind==AST_IDENTIFIER
            ? lookup(s,callee->text) : NULL;
        if (!fn) {
            diag_add("SEM003", SEV_WARNING, n->loc, callee?callee->text:NULL,
                     "External function '%s' has no visible declaration; call signature cannot be verified",
                     callee && callee->text ? callee->text : "");
            for (const AstNode *a=callee?callee->next:NULL;a;a=a->next) (void)expr_type(a,s);
            return "int";
        }
        if (!fn->is_function) {
            diag_add("SEM007", SEV_ERROR, n->loc, callee->text,
                     "'%s' is not a function", callee->text);
            for (const AstNode *a=callee->next;a;a=a->next) (void)expr_type(a,s);
            return "int";
        }
        size_t argc=0, i=0;
        for (const AstNode *a=callee->next;a;a=a->next) {
            const char *actual=expr_type(a,s);
            if (i < fn->parameter_count &&
                !compatible(fn->parameter_types[i], actual))
                diag_add("SEM012", SEV_ERROR, a->loc, callee->text,
                         "Argument %zu of '%s' has type '%s'; expected '%s'",
                         i+1, fn->name, actual, fn->parameter_types[i]);
            ++argc; ++i;
        }
        if (argc != fn->parameter_count)
            diag_add("SEM011", SEV_ERROR, n->loc, fn->name,
                     "Function '%s' expects %zu argument(s), but %zu provided",
                     fn->name, fn->parameter_count, argc);
        return fn->type;
    }
    case AST_INDEX:
        (void)expr_type(n->child,s);
        if (n->child && n->child->next) (void)expr_type(n->child->next,s);
        return "int";
    case AST_CONDITIONAL: {
        const AstNode *c=n->child,*a=c?c->next:NULL,*b=a?a->next:NULL;
        (void)expr_type(c,s); return promote(expr_type(a,s),expr_type(b,s));
    }
    default:
        for (const AstNode *c=n->child;c;c=c->next) (void)expr_type(c,s);
        return "int";
    }
}

static void visit_stmt(const AstNode *n, Scope *s) {
    if (!n) return;
    switch (n->kind) {
    case AST_DECLARATION: visit_decl(n,s); break;
    case AST_BLOCK: {
        Scope *inner=scope_new(s);
        for (const AstNode *c=n->child;c;c=c->next) visit_stmt(c,inner);
        scope_free(inner); break;
    }
    case AST_FUNCTION: {
        const char *previous_return=active_return_type;
        int previous_loop=active_loop_depth;
        active_return_type=n->type_name?n->type_name:"int"; active_loop_depth=0;
        Scope *fn=scope_new(s);
        for (const AstNode *c=n->child;c;c=c->next) {
            if (c->kind==AST_PARAMETER_LIST) {
                for (const AstNode *p=c->child;p;p=p->next)
                    if (p->kind==AST_PARAMETER && p->text)
                        (void)declare(fn,p->text,p->type_name?p->type_name:"int",0,1,p->loc);
            } else if (c->kind==AST_BLOCK) visit_stmt(c,fn);
        }
        scope_free(fn); active_return_type=previous_return; active_loop_depth=previous_loop;
        break;
    }
    case AST_IF: {
        const AstNode *condition = n->child;
        const AstNode *then_branch = condition ? condition->next : NULL;
        const AstNode *else_branch = then_branch ? then_branch->next : NULL;
        if (condition) (void)expr_type(condition, s);

        int truth = constant_truth(condition);
        InitSnapshot before = init_snapshot_take(s);

        /* Analyze only reachable branches for simple literal conditions. */
        if (truth != 0 && then_branch) visit_stmt(then_branch, s);
        InitSnapshot then_state = init_snapshot_take(s);

        init_snapshot_restore(&before);
        if (truth != 1 && else_branch) visit_stmt(else_branch, s);
        InitSnapshot else_state = init_snapshot_take(s);

        if (truth == 1) {
            init_snapshot_restore(&then_state);
        } else if (truth == 0) {
            init_snapshot_restore(&else_state);
        } else {
            init_snapshot_merge(&before, &then_state, &else_state);
        }

        init_snapshot_free(&before);
        init_snapshot_free(&then_state);
        init_snapshot_free(&else_state);
        break;
    }
    case AST_WHILE: {
        const AstNode *condition = n->child;
        const AstNode *body = condition ? condition->next : NULL;

        /* A while condition executes at least once, even when its body
         * executes zero times. Preserve only effects of that first test. */
        if (condition) (void)expr_type(condition, s);
        InitSnapshot after_first_test = init_snapshot_take(s);

        ++active_loop_depth;
        if (body) visit_stmt(body, s);
        --active_loop_depth;

        /* The body is speculative: the condition may be false initially. */
        init_snapshot_restore(&after_first_test);
        init_snapshot_free(&after_first_test);
        break;
    }
    case AST_DO_WHILE: {
        const AstNode *body = n->child;
        const AstNode *condition = body ? body->next : NULL;
        int may_break = has_break_for_current_loop(body);
        InitSnapshot before_body = init_snapshot_take(s);

        /* A do-while body executes at least once. Its assignments therefore
         * survive on normal condition exits. A current-loop break can exit
         * before those assignments, so use the conservative incoming state. */
        ++active_loop_depth;
        if (body) visit_stmt(body, s);
        --active_loop_depth;

        if (may_break) init_snapshot_restore(&before_body);
        InitSnapshot before_condition = init_snapshot_take(s);
        if (condition) (void)expr_type(condition, s);

        /* A break bypasses the condition, so its side effects are not
         * definitely executed on every exit path. */
        if (may_break) init_snapshot_restore(&before_condition);

        init_snapshot_free(&before_condition);
        init_snapshot_free(&before_body);
        break;
    }
    case AST_FOR: {
        const AstNode *init = n->child;
        const AstNode *condition = init ? init->next : NULL;
        const AstNode *step = condition ? condition->next : NULL;
        const AstNode *body = step ? step->next : NULL;

        /* A declaration in the for initializer is scoped to the loop. */
        Scope *loop_scope = scope_new(s);
        if (init && init->kind != AST_EMPTY) {
            if (init->kind == AST_DECLARATION) visit_decl(init, loop_scope);
            else (void)expr_type(init, loop_scope);
        }

        int condition_truth = 1; /* An omitted for-condition means true. */
        if (condition && condition->kind != AST_EMPTY) {
            (void)expr_type(condition, loop_scope);
            condition_truth = constant_truth(condition);
        }

        /* Initializer and first condition evaluation are guaranteed. The
         * body and step may execute zero times, so their writes do not flow
         * to the statement following the loop. */
        InitSnapshot after_init_and_test = init_snapshot_take(loop_scope);
        ++active_loop_depth;
        if (body && condition_truth != 0) visit_stmt(body, loop_scope);
        if (step && step->kind != AST_EMPTY && condition_truth != 0)
            (void)expr_type(step, loop_scope);
        --active_loop_depth;

        init_snapshot_restore(&after_init_and_test);
        init_snapshot_free(&after_init_and_test);
        scope_free(loop_scope);
        break;
    }
    case AST_RETURN: {
        const char *expected=active_return_type?active_return_type:"int";
        if (!n->child) {
            if (strcmp(expected,"void"))
                diag_add("SEM008",SEV_ERROR,n->loc,NULL,
                         "Non-void function should return a value of type '%s'",expected);
        } else {
            const char *actual=expr_type(n->child,s);
            if (!strcmp(expected,"void") || !compatible(expected,actual))
                diag_add("SEM008",SEV_ERROR,n->loc,NULL,
                         "Return type '%s' is incompatible with function return type '%s'",
                         actual,expected);
        }
        break;
    }
    case AST_EXPRESSION_STATEMENT:
        if (n->child) (void)expr_type(n->child,s);
        break;
    case AST_BREAK:
        if (!active_loop_depth) diag_add("SEM009",SEV_ERROR,n->loc,NULL,
            "'break' statement is only valid inside a loop");
        break;
    case AST_CONTINUE:
        if (!active_loop_depth) diag_add("SEM010",SEV_ERROR,n->loc,NULL,
            "'continue' statement is only valid inside a loop");
        break;
    default: (void)expr_type(n,s); break;
    }
}

int semantic_analyze(const AstNode *root) {
    Scope *global=scope_new(NULL);
    const AstNode *n;
    for (n=root?root->child:NULL;n;n=n->next) {
        if (n->kind==AST_FUNCTION) {
            Symbol *fn=declare(global,n->text?n->text:"<anonymous>",
                              n->type_name?n->type_name:"int",1,1,n->loc);
            if (fn) set_signature(fn,n);
        }
    }
    for (n=root?root->child:NULL;n;n=n->next)
        if (n->kind==AST_DECLARATION) visit_decl(n,global);
    for (n=root?root->child:NULL;n;n=n->next)
        if (n->kind==AST_FUNCTION) visit_stmt(n,global);
    scope_free(global);
    return diag_error_count();
}
