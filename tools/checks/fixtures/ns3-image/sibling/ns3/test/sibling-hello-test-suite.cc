// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only
#include "ns3/sibling-hello.h"
#include "ns3/test.h"

using namespace ns3;

class SiblingHelloTestCase : public TestCase {
public:
    SiblingHelloTestCase() : TestCase("the sibling ../core is compiled in") {}

private:
    void DoRun() override {
        NS_TEST_ASSERT_MSG_EQ(SiblingHelloAnswer(), 42, "the answer of ../core/sibling-core.h");
    }
};

class SiblingHelloTestSuite : public TestSuite {
public:
    SiblingHelloTestSuite() : TestSuite("sibling-hello", Type::UNIT) {
        AddTestCase(new SiblingHelloTestCase, TestCase::Duration::QUICK);
    }
};

static SiblingHelloTestSuite g_siblingHelloTestSuite;
