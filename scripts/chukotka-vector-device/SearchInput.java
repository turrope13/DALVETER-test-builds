package ru.dalveter.probe;

import android.app.Instrumentation;
import android.os.Bundle;
import android.os.SystemClock;
import android.view.accessibility.AccessibilityNodeInfo;

// Disposable AVD helper only; a matching target must be focused, visible and editable.
public final class SearchInput extends Instrumentation {
    private static final String APP = "ru.dikora.app.chukotkapilot";
    private Bundle args;
    @Override public void onCreate(Bundle b) { args=b; start(); }
    @Override public void onStart() {
        String query=args==null ? null : args.getString("query");
        Bundle result=new Bundle();
        if (!"чукотский".equals(query) && !"энурмино".equals(query)) {
            result.putString("stream","Unsupported fixture query\n"); finish(0,result); return;
        }
        for (int retry=0;retry<12;retry++) {
            AccessibilityNodeInfo root=getUiAutomation().getRootInActiveWindow();
            AccessibilityNodeInfo field=root==null ? null : root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
            if (field!=null && APP.contentEquals(field.getPackageName())
                && field.isVisibleToUser() && field.isEditable() && field.isFocused() && field.isEnabled()) {
                Bundle set=new Bundle();
                set.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,query);
                if (field.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT,set)) {
                    result.putString("stream","UNICODE_QUERY_SET\n"); finish(-1,result); return;
                }
            }
            SystemClock.sleep(300);
        }
        result.putString("stream","No approved focused field\n"); finish(0,result);
    }
}
