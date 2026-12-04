#include "cfg.h"
#include "diag.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct FlowVariable {
    char *name;
    int initially_initialized;
} FlowVariable;

typedef struct FlowName {
    char *name;
    size_t variable;
    struct FlowName *next;
} FlowName;

typedef struct FlowScope {
    struct FlowScope *parent;
    FlowName *names;
} FlowScope;

typedef struct FlowBinding {
    const AstNode *node;
    size_t variable;
} FlowBinding;

typedef struct FlowNode {
    int successors[2];
    unsigned successor_count;
    int operation; /* 0 = no operation, 1 = read, 2 = write */
    size_t variable;
    SrcLoc location;
} FlowNode;

typedef struct FlowGraph {
    FlowVariable *variables;
    size_t variable_count;
    size_t variable_capacity;
    FlowBinding *bindings;
    size_t binding_count;
    size_t binding_capacity;
    FlowNode *nodes;
    size_t node_count;
    size_t node_capacity;
} FlowGraph;

typedef struct PredList {
    int *items;
    size_t count;
    size_t capacity;
} PredList;

static void *flow_calloc(size_t count, size_t size) {
    void *memory = calloc(count, size);
    if (!memory && count != 0 && size != 0) {
        fputs("out of memory while building control-flow graph\n", stderr);
        exit(2);
    }
    return memory;
}

static char *flow_strdup(const char *text) {
    size_t length = strlen(text ? text : "") + 1;
    char *copy = flow_calloc(length, 1);
    memcpy(copy, text ? text : "", length);
    return copy;
}

static void flow_scope_init(FlowScope *scope, FlowScope *parent) {
    scope->parent = parent;
    scope->names = NULL;
}

static void flow_scope_destroy(FlowScope *scope) {
    FlowName *entry = scope->names;
    while (entry) {
        FlowName *next = entry->next;
        free(entry->name);
        free(entry);
        entry = next;
    }
    scope->names = NULL;
}

static size_t flow_add_variable(FlowGraph *graph, FlowScope *scope,
                                const char *name, int initialized) {
    for (FlowName *entry = scope->names; entry; entry = entry->next)
        if (!strcmp(entry->name, name ? name : ""))
            return entry->variable;

    if (graph->variable_count == graph->variable_capacity) {
        size_t capacity = graph->variable_capacity
            ? graph->variable_capacity * 2 : 16;
        FlowVariable *grown = realloc(graph->variables,
                                      capacity * sizeof *grown);
        if (!grown) {
            fputs("out of memory while registering flow variables\n", stderr);
            exit(2);
        }
        graph->variables = grown;
        graph->variable_capacity = capacity;
    }

    size_t id = graph->variable_count++;
    graph->variables[id].name = flow_strdup(name);
    graph->variables[id].initially_initialized = initialized;

    FlowName *entry = flow_calloc(1, sizeof *entry);
    entry->name = flow_strdup(name);
    entry->variable = id;
    entry->next = scope->names;
    scope->names = entry;
    return id;
}

static int flow_lookup(FlowScope *scope, const char *name, size_t *variable) {
    for (FlowScope *current = scope; current; current = current->parent) {
        for (FlowName *entry = current->names; entry; entry = entry->next) {
            if (!strcmp(entry->name, name ? name : "")) {
                if (variable) *variable = entry->variable;
                return 1;
            }
        }
    }
    return 0;
}

static void flow_bind(FlowGraph *graph, const AstNode *node, size_t variable) {
    if (graph->binding_count == graph->binding_capacity) {
        size_t capacity = graph->binding_capacity
            ? graph->binding_capacity * 2 : 32;
        FlowBinding *grown = realloc(graph->bindings,
                                     capacity * sizeof *grown);
        if (!grown) {
            fputs("out of memory while binding flow identifiers\n", stderr);
            exit(2);
        }
        graph->bindings = grown;
        graph->binding_capacity = capacity;
    }
    graph->bindings[graph->binding_count].node = node;
    graph->bindings[graph->binding_count].variable = variable;
    ++graph->binding_count;
}

static int flow_bound_variable(const FlowGraph *graph, const AstNode *node,
                               size_t *variable) {
    for (size_t i = graph->binding_count; i > 0; --i) {
        if (graph->bindings[i - 1].node == node) {
            if (variable) *variable = graph->bindings[i - 1].variable;
            return 1;
        }
    }
    return 0;
}

static void flow_prepass_expression(FlowGraph *graph, FlowScope *scope,
                                    const AstNode *expression) {
    if (!expression) return;
    if (expression->kind == AST_IDENTIFIER) {
        size_t variable;
        if (flow_lookup(scope, expression->text, &variable))
            flow_bind(graph, expression, variable);
    }
    for (const AstNode *child = expression->child; child; child = child->next)
        flow_prepass_expression(graph, scope, child);
}

static void flow_prepass_declaration(FlowGraph *graph, FlowScope *scope,
                                     const AstNode *declaration,
                                     int global_declaration) {
    for (const AstNode *item = declaration ? declaration->child : NULL;
         item; item = item->next) {
        if (item->kind != AST_DECLARATOR || !item->text) continue;
        size_t declared = flow_add_variable(graph, scope, item->text,
                                            global_declaration);
        flow_bind(graph, item, declared);
        if (item->child)
            flow_prepass_expression(graph, scope, item->child);
    }
}

static void flow_prepass_statement(FlowGraph *graph, FlowScope *scope,
                                   const AstNode *statement) {
    if (!statement) return;
    switch (statement->kind) {
    case AST_BLOCK: {
        FlowScope inner;
        flow_scope_init(&inner, scope);
        for (const AstNode *item = statement->child; item; item = item->next)
            flow_prepass_statement(graph, &inner, item);
        flow_scope_destroy(&inner);
        break;
    }
    case AST_DECLARATION:
        flow_prepass_declaration(graph, scope, statement, 0);
        break;
    case AST_IF: {
        const AstNode *condition = statement->child;
        const AstNode *then_branch = condition ? condition->next : NULL;
        const AstNode *else_branch = then_branch ? then_branch->next : NULL;
        flow_prepass_expression(graph, scope, condition);
        flow_prepass_statement(graph, scope, then_branch);
        flow_prepass_statement(graph, scope, else_branch);
        break;
    }
    case AST_WHILE: {
        const AstNode *condition = statement->child;
        const AstNode *body = condition ? condition->next : NULL;
        flow_prepass_expression(graph, scope, condition);
        flow_prepass_statement(graph, scope, body);
        break;
    }
    case AST_DO_WHILE: {
        const AstNode *body = statement->child;
        const AstNode *condition = body ? body->next : NULL;
        flow_prepass_statement(graph, scope, body);
        flow_prepass_expression(graph, scope, condition);
        break;
    }
    case AST_FOR: {
        const AstNode *init = statement->child;
        const AstNode *condition = init ? init->next : NULL;
        const AstNode *step = condition ? condition->next : NULL;
        const AstNode *body = step ? step->next : NULL;
        FlowScope loop_scope;
        flow_scope_init(&loop_scope, scope);
        if (init && init->kind == AST_DECLARATION)
            flow_prepass_declaration(graph, &loop_scope, init, 0);
        else
            flow_prepass_expression(graph, &loop_scope, init);
        flow_prepass_expression(graph, &loop_scope, condition);
        flow_prepass_expression(graph, &loop_scope, step);
        flow_prepass_statement(graph, &loop_scope, body);
        flow_scope_destroy(&loop_scope);
        break;
    }
    case AST_RETURN:
    case AST_EXPRESSION_STATEMENT:
        flow_prepass_expression(graph, scope, statement->child);
        break;
    default:
        flow_prepass_expression(graph, scope, statement);
        break;
    }
}

static int flow_new_node(FlowGraph *graph, int operation, size_t variable,
                         SrcLoc location) {
    if (graph->node_count == graph->node_capacity) {
        size_t capacity = graph->node_capacity ? graph->node_capacity * 2 : 32;
        FlowNode *grown = realloc(graph->nodes, capacity * sizeof *grown);
        if (!grown) {
            fputs("out of memory while creating CFG nodes\n", stderr);
            exit(2);
        }
        graph->nodes = grown;
        graph->node_capacity = capacity;
    }
    int id = (int)graph->node_count++;
    FlowNode *node = &graph->nodes[id];
    node->successors[0] = -1;
    node->successors[1] = -1;
    node->successor_count = 0;
    node->operation = operation;
    node->variable = variable;
    node->location = location;
    return id;
}

static void flow_add_edge(FlowGraph *graph, int from, int to) {
    if (from < 0 || to < 0) return;
    FlowNode *node = &graph->nodes[from];
    for (unsigned i = 0; i < node->successor_count; ++i)
        if (node->successors[i] == to) return;
    if (node->successor_count < 2)
        node->successors[node->successor_count++] = to;
}

static int flow_make_operation(FlowGraph *graph, int operation,
                               size_t variable, SrcLoc location, int next) {
    int node = flow_new_node(graph, operation, variable, location);
    flow_add_edge(graph, node, next);
    return node;
}

static int flow_build_expression(FlowGraph *graph, const AstNode *expression,
                                 int next);

static int flow_build_expression_children(FlowGraph *graph,
                                          const AstNode *first, int next) {
    size_t count = 0, capacity = 8;
    const AstNode **items = flow_calloc(capacity, sizeof *items);
    for (const AstNode *item = first; item; item = item->next) {
        if (count == capacity) {
            capacity *= 2;
            const AstNode **grown = realloc((void *)items,
                                            capacity * sizeof *grown);
            if (!grown) {
                free((void *)items);
                fputs("out of memory while walking expression children\n", stderr);
                exit(2);
            }
            items = grown;
        }
        items[count++] = item;
    }
    int entry = next;
    while (count > 0)
        entry = flow_build_expression(graph, items[--count], entry);
    free((void *)items);
    return entry;
}

static int flow_constant_truth(const AstNode *expression) {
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
        !strcmp(expression->text, "!")) {
        int value = flow_constant_truth(expression->child);
        return value < 0 ? -1 : !value;
    }
    return -1;
}

static int flow_build_condition(FlowGraph *graph, const AstNode *condition,
                                int when_true, int when_false) {
    if (!condition) return when_true;
    if (condition->kind == AST_UNARY && condition->text &&
        !strcmp(condition->text, "!"))
        return flow_build_condition(graph, condition->child,
                                    when_false, when_true);

    if (condition->kind == AST_BINARY && condition->text &&
        !strcmp(condition->text, "&&")) {
        int right = flow_build_condition(graph, condition->child
                                         ? condition->child->next : NULL,
                                         when_true, when_false);
        return flow_build_condition(graph, condition->child, right, when_false);
    }
    if (condition->kind == AST_BINARY && condition->text &&
        !strcmp(condition->text, "||")) {
        int right = flow_build_condition(graph, condition->child
                                         ? condition->child->next : NULL,
                                         when_true, when_false);
        return flow_build_condition(graph, condition->child, when_true, right);
    }
    if (condition->kind == AST_CONDITIONAL) {
        const AstNode *test = condition->child;
        const AstNode *yes = test ? test->next : NULL;
        const AstNode *no = yes ? yes->next : NULL;
        int yes_entry = flow_build_condition(graph, yes, when_true, when_false);
        int no_entry = flow_build_condition(graph, no, when_true, when_false);
        return flow_build_condition(graph, test, yes_entry, no_entry);
    }

    int branch = flow_new_node(graph, 0, 0, condition->loc);
    int truth = flow_constant_truth(condition);
    if (truth == 1) flow_add_edge(graph, branch, when_true);
    else if (truth == 0) flow_add_edge(graph, branch, when_false);
    else {
        flow_add_edge(graph, branch, when_true);
        flow_add_edge(graph, branch, when_false);
    }
    return flow_build_expression(graph, condition, branch);
}

static int flow_build_expression(FlowGraph *graph, const AstNode *expression,
                                 int next) {
    if (!expression) return next;

    if (expression->kind == AST_IDENTIFIER) {
        size_t variable;
        if (!flow_bound_variable(graph, expression, &variable)) return next;
        return flow_make_operation(graph, 1, variable, expression->loc, next);
    }

    if (expression->kind == AST_ASSIGNMENT) {
        const AstNode *lhs = expression->child;
        const AstNode *rhs = lhs ? lhs->next : NULL;
        size_t variable;
        int has_direct_target = lhs && lhs->kind == AST_IDENTIFIER &&
            flow_bound_variable(graph, lhs, &variable);
        int write = has_direct_target
            ? flow_make_operation(graph, 2, variable, lhs->loc, next) : next;
        int rhs_entry = flow_build_expression(graph, rhs, write);
        if (expression->text && strcmp(expression->text, "=") != 0 &&
            has_direct_target)
            return flow_make_operation(graph, 1, variable, lhs->loc, rhs_entry);
        if (!has_direct_target && lhs && lhs->kind != AST_IDENTIFIER)
            return flow_build_expression(graph, lhs, rhs_entry);
        return rhs_entry;
    }

    if (expression->kind == AST_UNARY && expression->text &&
        (!strcmp(expression->text, "++") ||
         !strcmp(expression->text, "--") ||
         !strcmp(expression->text, "post++") ||
         !strcmp(expression->text, "post--"))) {
        const AstNode *operand = expression->child;
        size_t variable;
        if (operand && operand->kind == AST_IDENTIFIER &&
            flow_bound_variable(graph, operand, &variable)) {
            int write = flow_make_operation(graph, 2, variable,
                                            operand->loc, next);
            return flow_make_operation(graph, 1, variable,
                                       operand->loc, write);
        }
        return flow_build_expression(graph, operand, next);
    }

    if (expression->kind == AST_BINARY && expression->text &&
        (!strcmp(expression->text, "&&") || !strcmp(expression->text, "||")))
        return flow_build_condition(graph, expression, next, next);

    if (expression->kind == AST_CONDITIONAL) {
        const AstNode *condition = expression->child;
        const AstNode *yes = condition ? condition->next : NULL;
        const AstNode *no = yes ? yes->next : NULL;
        int yes_entry = flow_build_expression(graph, yes, next);
        int no_entry = flow_build_expression(graph, no, next);
        return flow_build_condition(graph, condition, yes_entry, no_entry);
    }

    return flow_build_expression_children(graph, expression->child, next);
}

static int flow_build_declaration(FlowGraph *graph, const AstNode *declaration,
                                  int next) {
    size_t count = 0, capacity = 8;
    const AstNode **items = flow_calloc(capacity, sizeof *items);
    for (const AstNode *item = declaration ? declaration->child : NULL;
         item; item = item->next) {
        if (count == capacity) {
            capacity *= 2;
            const AstNode **grown = realloc((void *)items,
                                            capacity * sizeof *grown);
            if (!grown) {
                free((void *)items);
                fputs("out of memory while building declaration flow\n", stderr);
                exit(2);
            }
            items = grown;
        }
        items[count++] = item;
    }

    int entry = next;
    while (count > 0) {
        const AstNode *declarator = items[--count];
        size_t variable;
        if (declarator->kind != AST_DECLARATOR || !declarator->child ||
            !flow_bound_variable(graph, declarator, &variable))
            continue;
        int write = flow_make_operation(graph, 2, variable,
                                        declarator->loc, entry);
        entry = flow_build_expression(graph, declarator->child, write);
    }
    free((void *)items);
    return entry;
}

/* Declarator nodes are not expression identifiers; bind them to their own
 * variable ID so initializer completion can emit the corresponding write. */
static void flow_bind_declarator(FlowGraph *graph, const AstNode *declarator,
                                 size_t variable) {
    flow_bind(graph, declarator, variable);
}

static int flow_build_statement(FlowGraph *graph, const AstNode *statement,
                                int next, int break_target,
                                int continue_target) {
    if (!statement) return next;

    switch (statement->kind) {
    case AST_BLOCK: {
        size_t count = 0, capacity = 8;
        const AstNode **items = flow_calloc(capacity, sizeof *items);
        for (const AstNode *item = statement->child; item; item = item->next) {
            if (count == capacity) {
                capacity *= 2;
                const AstNode **grown = realloc((void *)items,
                                                capacity * sizeof *grown);
                if (!grown) {
                    free((void *)items);
                    fputs("out of memory while building block CFG\n", stderr);
                    exit(2);
                }
                items = grown;
            }
            items[count++] = item;
        }
        int entry = next;
        while (count > 0)
            entry = flow_build_statement(graph, items[--count], entry,
                                         break_target, continue_target);
        free((void *)items);
        return entry;
    }
    case AST_DECLARATION:
        return flow_build_declaration(graph, statement, next);
    case AST_EXPRESSION_STATEMENT:
        return flow_build_expression(graph, statement->child, next);
    case AST_IF: {
        const AstNode *condition = statement->child;
        const AstNode *then_branch = condition ? condition->next : NULL;
        const AstNode *else_branch = then_branch ? then_branch->next : NULL;
        int then_entry = flow_build_statement(graph, then_branch, next,
                                              break_target, continue_target);
        int else_entry = else_branch
            ? flow_build_statement(graph, else_branch, next,
                                   break_target, continue_target)
            : next;
        return flow_build_condition(graph, condition, then_entry, else_entry);
    }
    case AST_WHILE: {
        const AstNode *condition = statement->child;
        const AstNode *body = condition ? condition->next : NULL;
        int body_placeholder = flow_new_node(graph, 0, 0, statement->loc);
        int condition_entry = flow_build_condition(graph, condition,
                                                   body_placeholder, next);
        int body_entry = flow_build_statement(graph, body, condition_entry,
                                              next, condition_entry);
        flow_add_edge(graph, body_placeholder, body_entry);
        return condition_entry;
    }
    case AST_DO_WHILE: {
        const AstNode *body = statement->child;
        const AstNode *condition = body ? body->next : NULL;
        int body_placeholder = flow_new_node(graph, 0, 0, statement->loc);
        int condition_entry = flow_build_condition(graph, condition,
                                                   body_placeholder, next);
        int body_entry = flow_build_statement(graph, body, condition_entry,
                                              next, condition_entry);
        flow_add_edge(graph, body_placeholder, body_entry);
        return body_entry;
    }
    case AST_FOR: {
        const AstNode *init = statement->child;
        const AstNode *condition = init ? init->next : NULL;
        const AstNode *step = condition ? condition->next : NULL;
        const AstNode *body = step ? step->next : NULL;
        int body_placeholder = flow_new_node(graph, 0, 0, statement->loc);
        int condition_entry = (!condition || condition->kind == AST_EMPTY)
            ? body_placeholder
            : flow_build_condition(graph, condition, body_placeholder, next);
        int step_entry = (!step || step->kind == AST_EMPTY)
            ? condition_entry
            : flow_build_expression(graph, step, condition_entry);
        int body_entry = flow_build_statement(graph, body, step_entry,
                                              next, step_entry);
        flow_add_edge(graph, body_placeholder, body_entry);
        if (!init || init->kind == AST_EMPTY) return condition_entry;
        if (init->kind == AST_DECLARATION)
            return flow_build_declaration(graph, init, condition_entry);
        return flow_build_expression(graph, init, condition_entry);
    }
    case AST_BREAK:
        return flow_make_operation(graph, 0, 0, statement->loc, break_target);
    case AST_CONTINUE:
        return flow_make_operation(graph, 0, 0, statement->loc, continue_target);
    case AST_RETURN: {
        int terminal = flow_new_node(graph, 0, 0, statement->loc);
        return flow_build_expression(graph, statement->child, terminal);
    }
    default:
        return flow_build_expression(graph, statement, next);
    }
}

static void flow_pred_add(PredList *predecessors, int predecessor) {
    if (predecessors->count == predecessors->capacity) {
        size_t capacity = predecessors->capacity
            ? predecessors->capacity * 2 : 4;
        int *grown = realloc(predecessors->items, capacity * sizeof *grown);
        if (!grown) {
            fputs("out of memory while building CFG predecessors\n", stderr);
            exit(2);
        }
        predecessors->items = grown;
        predecessors->capacity = capacity;
    }
    predecessors->items[predecessors->count++] = predecessor;
}

static void flow_analyze_graph(FlowGraph *graph, int entry) {
    const size_t node_count = graph->node_count;
    const size_t variable_count = graph->variable_count;
    if (!node_count || entry < 0) return;
    if (variable_count && node_count > SIZE_MAX / variable_count) {
        fputs("CFG data-flow matrix is too large\n", stderr);
        return;
    }
    const size_t stride = variable_count ? variable_count : 1;
    size_t cells = node_count * stride;
    unsigned char *in = flow_calloc(cells, sizeof *in);
    unsigned char *out = flow_calloc(cells, sizeof *out);
    unsigned char *reachable = flow_calloc(node_count, sizeof *reachable);
    unsigned char *queued = flow_calloc(node_count, sizeof *queued);
    int *queue = flow_calloc(node_count, sizeof *queue);
    PredList *predecessors = flow_calloc(node_count, sizeof *predecessors);

    for (size_t i = 0; i < node_count; ++i) {
        for (size_t v = 0; v < variable_count; ++v) {
            in[i * stride + v] = 1;  /* must-analysis top */
            out[i * stride + v] = 1;
        }
        for (unsigned edge = 0; edge < graph->nodes[i].successor_count; ++edge) {
            int successor = graph->nodes[i].successors[edge];
            if (successor >= 0 && (size_t)successor < node_count)
                flow_pred_add(&predecessors[successor], (int)i);
        }
    }

    /* Reachability is separate from the must-analysis so unreachable code
     * after return or an unconditional loop does not produce false warnings. */
    size_t head = 0, tail = 0, queued_count = 0;
    reachable[entry] = 1;
    queue[tail] = entry;
    tail = (tail + 1) % node_count;
    queued_count = 1;
    while (queued_count) {
        int current = queue[head];
        head = (head + 1) % node_count;
        --queued_count;
        const FlowNode *node = &graph->nodes[current];
        for (unsigned edge = 0; edge < node->successor_count; ++edge) {
            int successor = node->successors[edge];
            if (successor < 0 || (size_t)successor >= node_count ||
                reachable[successor]) continue;
            reachable[successor] = 1;
            queue[tail] = successor;
            tail = (tail + 1) % node_count;
            ++queued_count;
        }
    }

    /* Seed every reachable node once; changes are propagated only along CFG
     * edges. The descending intersection solution reaches a fixed point. */
    head = tail = queued_count = 0;
    for (size_t i = 0; i < node_count; ++i) {
        if (!reachable[i]) continue;
        queue[tail] = (int)i;
        tail = (tail + 1) % node_count;
        ++queued_count;
        queued[i] = 1;
    }
    while (queued_count) {
        int current = queue[head];
        head = (head + 1) % node_count;
        --queued_count;
        queued[current] = 0;

        unsigned char *node_in = in + (size_t)current * stride;
        unsigned char *node_out = out + (size_t)current * stride;
        int in_changed = 0;
        if (current == entry) {
            for (size_t v = 0; v < variable_count; ++v) {
                unsigned char value =
                    (unsigned char)graph->variables[v].initially_initialized;
                if (node_in[v] != value) {
                    node_in[v] = value;
                    in_changed = 1;
                }
            }
        } else {
            for (size_t v = 0; v < variable_count; ++v) {
                unsigned char value = 1;
                for (size_t p = 0; p < predecessors[current].count; ++p) {
                    int predecessor = predecessors[current].items[p];
                    if (reachable[predecessor])
                        value = (unsigned char)(value &&
                            out[(size_t)predecessor * stride + v]);
                }
                if (node_in[v] != value) {
                    node_in[v] = value;
                    in_changed = 1;
                }
            }
        }

        unsigned char *next_out = flow_calloc(variable_count, sizeof *next_out);
        if (variable_count) memcpy(next_out, node_in, variable_count);
        const FlowNode *node = &graph->nodes[current];
        if (node->operation == 2 && node->variable < variable_count)
            next_out[node->variable] = 1;
        int out_changed = 0;
        for (size_t v = 0; v < variable_count; ++v) {
            if (node_out[v] != next_out[v]) {
                node_out[v] = next_out[v];
                out_changed = 1;
            }
        }
        free(next_out);

        if (out_changed || in_changed) {
            for (unsigned edge = 0; edge < node->successor_count; ++edge) {
                int successor = node->successors[edge];
                if (successor < 0 || !reachable[successor] || queued[successor])
                    continue;
                queue[tail] = successor;
                tail = (tail + 1) % node_count;
                ++queued_count;
                queued[successor] = 1;
            }
        }
    }

    /* Emit warnings only after the fixed point has stabilized. */
    for (size_t i = 0; i < node_count; ++i) {
        if (!reachable[i]) continue;
        const FlowNode *node = &graph->nodes[i];
        if (node->operation == 1 && node->variable < variable_count &&
            !in[i * stride + node->variable]) {
            const char *name = graph->variables[node->variable].name;
            diag_add("SEM013", SEV_WARNING, node->location, name,
                     "Variable '%s' may be read before it is initialized",
                     name);
        }
    }

    for (size_t i = 0; i < node_count; ++i) free(predecessors[i].items);
    free(predecessors);
    free(queue);
    free(queued);
    free(reachable);
    free(out);
    free(in);
}

static void flow_graph_destroy(FlowGraph *graph) {
    for (size_t i = 0; i < graph->variable_count; ++i)
        free(graph->variables[i].name);
    free(graph->variables);
    free(graph->bindings);
    free(graph->nodes);
    memset(graph, 0, sizeof *graph);
}

void cfg_analyze_function(const AstNode *function,
                          const AstNode *translation_unit) {
    if (!function || function->kind != AST_FUNCTION) return;

    FlowGraph graph = {0};
    FlowScope global_scope;
    flow_scope_init(&global_scope, NULL);

    /* File-scope objects have static storage duration and begin initialized. */
    for (const AstNode *external = translation_unit
             ? translation_unit->child : NULL;
         external; external = external->next)
        if (external->kind == AST_DECLARATION)
            flow_prepass_declaration(&graph, &global_scope, external, 1);

    FlowScope function_scope;
    flow_scope_init(&function_scope, &global_scope);
    const AstNode *parameters = function->child;
    const AstNode *body = parameters ? parameters->next : NULL;
    for (const AstNode *parameter = parameters ? parameters->child : NULL;
         parameter; parameter = parameter->next) {
        if (parameter->kind == AST_PARAMETER && parameter->text)
            (void)flow_add_variable(&graph, &function_scope,
                                    parameter->text, 1);
    }
    flow_prepass_statement(&graph, &function_scope, body);

    int exit_node = flow_new_node(&graph, 0, 0, function->loc);
    int entry = flow_build_statement(&graph, body, exit_node, -1, -1);
    flow_analyze_graph(&graph, entry);

    flow_scope_destroy(&function_scope);
    flow_scope_destroy(&global_scope);
    flow_graph_destroy(&graph);
}
