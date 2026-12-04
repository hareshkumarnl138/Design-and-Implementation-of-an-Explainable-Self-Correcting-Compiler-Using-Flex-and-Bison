#ifndef CFG_H
#define CFG_H
#include "ast.h"

void cfg_analyze_function(const AstNode *function,
                          const AstNode *translation_unit);

#endif
